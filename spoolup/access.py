"""Per-host SSH identities owned by the local user, independent of any agent."""

import os
import stat
import subprocess
import tempfile
from pathlib import Path

from .portable import hostname

ACCOUNT = "pi"


def directory(host):
    return Path.home() / ".ssh" / "octopi-setup" / hostname(host)


def check_owner(path, *, folder=False):
    info = path.lstat()
    expected = stat.S_ISDIR if folder else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError(
            f"Unsafe SSH ownership, permissions or symlink at {path}. Stopped."
        )


def ensure_private(path, ssh_root=False):
    path.mkdir(mode=0o700, exist_ok=True)
    if ssh_root:
        info = path.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022
        ):
            raise ValueError("Check ownership and permissions of ~/.ssh.")
    else:
        check_owner(path, folder=True)


def publish(path, data):
    # Hard-link a complete file. Never replace another key or user configuration.
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        src = Path(tmp) / "new"
        src.write_text(data, encoding="utf-8")
        src.chmod(0o600)
        os.link(src, path)


def config(host):
    hostname(host)
    return (
        f"Host {host}\n    HostName {host}.local\n    User {ACCOUNT}\n"
        f"    IdentityFile ~/.ssh/octopi-setup/{host}/id_ed25519\n"
        "    IdentitiesOnly yes\n    ForwardAgent no\n"
        "    PreferredAuthentications publickey\n    StrictHostKeyChecking ask\n"
    )


def provision(host):
    """Called only after explicit card approval. Return just the public key."""
    dest = directory(host)
    base, ssh = dest.parent, dest.parent.parent
    ensure_private(ssh, ssh_root=True)
    ensure_private(base)
    ensure_private(dest)
    private = dest / "id_ed25519"
    public = dest / "id_ed25519.pub"
    if not os.path.lexists(private):
        if os.path.lexists(public):
            raise ValueError(
                "Private key missing. Choose a different hostname to avoid replacing a key."
            )
        with tempfile.TemporaryDirectory(dir=dest) as tmp:
            key = Path(tmp) / "key"
            subprocess.run(
                [
                    "/usr/bin/ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    f"octopi-setup:{host}",
                    "-f",
                    str(key),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
            )
            key.chmod(0o600)
            os.link(key, private)
    check_owner(private)
    derived = subprocess.check_output(
        ["/usr/bin/ssh-keygen", "-y", "-P", "", "-f", str(private)],
        stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    pub = " ".join(derived.split()[:2])
    if not os.path.lexists(public):
        publish(public, pub + "\n")
    check_owner(public)
    if public.read_text().strip() != pub:
        raise ValueError("SSH key pair mismatch. Existing files were left in place.")
    profile = dest / "config"
    if not os.path.lexists(profile):
        publish(profile, config(host))
    check_owner(profile)
    if profile.read_text() != config(host):
        raise ValueError("Unexpected SSH profile. Existing settings were preserved.")
    return pub


def connect(host, command):
    if os.name != "posix":
        raise ValueError(
            "SSH shortcuts currently run from the Mac used for installation."
        )
    if host is None:
        root = Path.home() / ".ssh" / "octopi-setup"
        profiles = [
            p.name
            for p in root.glob("*")
            if not p.is_symlink() and (p / "config").is_file()
        ]
        if len(profiles) != 1:
            raise ValueError(
                "Specify the Pi hostname when there is more than one profile."
                if profiles
                else "No local OctoPi SSH profile yet."
            )
        host = profiles[0]
    profile = checked_profile(host)
    from .pairing import options

    return subprocess.call(["/usr/bin/ssh", "-F", str(profile), *options(host), host, *command])


def checked_profile(host):
    dest = directory(host)
    for folder in (dest.parent, dest):
        check_owner(folder, folder=True)
    profile = dest / "config"
    check_owner(profile)
    check_owner(dest / "id_ed25519")
    if profile.read_text() != config(host):
        raise ValueError("Unexpected SSH profile.")
    return profile


def check_ssh(host):
    """Only run a no-op on a managed Pi with a previously trusted host key."""
    profile = checked_profile(host)
    from .pairing import options

    result = subprocess.run(
        [
            "/usr/bin/ssh", "-F", str(profile), *options(host),
            "-o", "StrictHostKeyChecking=yes",
            "-o", "BatchMode=yes",
            "-o", "UpdateHostKeys=no",
            "-o", "ConnectTimeout=5",
            host, "true",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    return result.returncode == 0
