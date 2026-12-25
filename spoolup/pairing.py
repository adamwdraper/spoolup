"""Authenticate a new Pi's SSH public key using a per-installation card secret."""

import hmac
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import access, report


class PairingError(ValueError):
    pass


@dataclass(frozen=True, repr=False)
class FirstBoot:
    host: str
    secret: str
    script: str


@contextmanager
def stage(boot):
    """Keep prior trust usable until Imager confirms the new card."""
    dest = access.directory(boot.host)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        path = Path(tmp) / "pending"
        path.write_text(boot.secret, encoding="ascii")
        path.chmod(0o600)
        def publish():
            os.replace(path, dest / "pairing")

        yield publish


def script(secret):
    # The host private key stays on the Pi. Use a dedicated path so the distro's
    # first-boot regeneration of /etc/ssh/ssh_host_* cannot invalidate the proof.
    if not re.fullmatch("[a-f0-9]{64}", secret):
        raise ValueError("Invalid pairing secret")
    return """python3 - <<'SPOOLUP_PAIR'
import hmac
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

key = Path('/etc/ssh/spoolup_ed25519')
if not key.exists():
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)], check=True)
public = subprocess.check_output(['ssh-keygen', '-y', '-f', str(key)]).split()[1]
tag = hmac.digest(bytes.fromhex('%s'), public, 'sha256').hex()
Path('/etc/ssh/sshd_config.d/01-spoolup.conf').write_text(
    'HostKey ' + str(key) + '\\nVersionAddendum SpoolUp-' + tag + '\\n')
SPOOLUP_PAIR""" % secret


def verified_key(scan, secret):
    # ssh-keyscan alone is untrusted. Only use the key authenticated by the card.
    keys = set(re.findall(rb"^\S+ ssh-ed25519 ([a-zA-Z0-9+/]{68})$", scan, re.M))
    tags = set(re.findall(rb"^# .*SSH-2\.0-.* SpoolUp-([a-f0-9]{64})\s*$", scan, re.M))
    if len(keys) == len(tags) == 1 and re.fullmatch("[a-f0-9]{64}", secret):
        key = keys.pop()
        expected = hmac.digest(bytes.fromhex(secret), key, "sha256").hex().encode()
        if hmac.compare_digest(expected, tags.pop()):
            return "ssh-ed25519 " + key.decode("ascii")
    raise PairingError("Cannot verify this Pi against the prepared card.")


def enroll(host, pending, pinned):
    access.check_owner(pending)
    address = host + ".local"
    scan = subprocess.run(
        ["/usr/bin/ssh-keyscan", "-T", "5", "-t", "ed25519", address],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
    )
    key = verified_key(scan.stdout + b"\n" + scan.stderr, pending.read_text())
    entry = f"{address} {key}\n"
    if os.path.lexists(pinned):
        access.check_owner(pinned)
        if pinned.read_text() != entry:
            raise PairingError("The saved Pi identity changed.")
    else:
        known = Path.home() / ".ssh/known_hosts"
        if known.exists():
            prior = subprocess.run(
                ["/usr/bin/ssh-keygen", "-F", address, "-f", str(known)],
                capture_output=True, timeout=5, text=True,
            )
            lines = [line.split() for line in prior.stdout.splitlines() if not line.startswith("#")]
            if prior.returncode not in (0, 1) or prior.stderr or (
                lines and not any(fields[1:3] == key.split() for fields in lines)
            ):
                raise PairingError("Check the existing SSH identity before pairing.")
        access.publish(pinned, entry)
        report.changed("partial")
    pending.unlink()
    report.changed("partial")


def options(host, *, allow_pairing=False):
    dest = access.directory(host)
    pending = dest / "pairing"
    pinned = dest / "known_hosts"
    if os.path.lexists(pending):
        if not allow_pairing:
            raise PairingError("Run onboard to verify the newly prepared Pi.")
        enroll(host, pending, pinned)
    if not os.path.lexists(pinned):
        return []  # Older installations continue using the standard SSH trust store.
    access.check_owner(pinned)
    return ["-o", f"UserKnownHostsFile=~/.ssh/octopi-setup/{host}/known_hosts",
            "-o", "GlobalKnownHostsFile=none",
            "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "StrictHostKeyChecking=yes",
            "-o", "UpdateHostKeys=no"]
