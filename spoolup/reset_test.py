"""Developer-only macOS reset for repeated first-install tests."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import access, portable

ROOT = Path(__file__).resolve().parents[1]
GENERATED = (".venv", "build", "spoolup.egg-info", ".ruff_cache", ".pytest_cache",
             "spoolup/__pycache__", "tests/__pycache__")
PROFILE = {"config", "id_ed25519", "id_ed25519.pub", "known_hosts", "pairing"}


class Stop(Exception):
    pass


def check_path(path, base):
    for part in path.relative_to(base).parts:
        base = base / part
        if base.is_symlink():
            raise Stop("Unexpected symlink. Check the test installation manually.")


def keychain(host, operation):
    result = subprocess.run(
        ["/usr/bin/security", operation + "-generic-password", "-a", "admin",
         "-s", "SpoolUp OctoPrint — " + host],
        stdin=subprocess.DEVNULL, capture_output=True,
    )
    if result.returncode not in (0, 44):  # errSecItemNotFound
        raise Stop("Could not check or update the OctoPrint Keychain item.")
    return result.returncode == 0


def codex_registration(home):
    """Identify only native SpoolUp registrations owned by this reset."""
    codex = shutil.which("codex")
    if not codex:
        if (home / ".local/share/spoolup/mcp").exists():
            raise Stop("Codex CLI unavailable. Check MCP registration before uninstalling.")
        return None
    result = subprocess.run([codex, "mcp", "get", "spoolup", "--json"],
                            capture_output=True, text=True, timeout=15)
    if result.returncode:
        if "No MCP server named 'spoolup' found" in result.stderr:
            return None
        raise Stop("Could not check the Codex SpoolUp registration.")
    config = json.loads(result.stdout)
    transport = config.get("transport") if isinstance(config, dict) else None
    commands = {str(root / "bin/spoolup-mcp") for root in
                (home / ".local/share/spoolup/mcp", ROOT / ".venv")}
    if (not isinstance(transport, dict) or transport.get("type") != "stdio"
            or transport.get("command") not in commands or transport.get("args")):
        raise Stop("Unrecognized Codex registration named spoolup. Review it manually.")
    return codex, transport["command"]


def plan(host, keep_image):
    home = Path.home()
    targets = {}
    for name in GENERATED:
        path = ROOT / name
        check_path(path, ROOT)
        if path.exists():
            if not path.is_dir() or (name == ".venv" and not (path / "pyvenv.cfg").is_file()):
                raise Stop("Unexpected checkout layout.")
            targets[path] = "Generated checkout files"
    if targets:
        tracked = subprocess.run(["git", "ls-files", "--", *GENERATED], cwd=ROOT,
                                 check=True, capture_output=True)
        if tracked.stdout:
            raise Stop("A generated directory contains tracked files.")

    mcp = home / ".local/share/spoolup/mcp"
    check_path(mcp, home)
    if mcp.exists():
        markers = (mcp / "pyvenv.cfg", mcp / "bin/spoolup-mcp")
        for marker in markers:
            check_path(marker, home)
        expected = {"bin", "include", "lib", "lib64", "share", "pyvenv.cfg", ".gitignore"}
        if (mcp.stat().st_uid != os.getuid() or not all(p.is_file() for p in markers)
                or any(p.name not in expected for p in mcp.iterdir())):
            raise Stop("Unexpected files or layout in the dedicated SpoolUp MCP environment.")
        targets[mcp] = "Dedicated SpoolUp MCP Python environment"

    cache = home / "Library/Caches"
    for folder, helper in (("local.octopi.setup", "OctoPi Wi-Fi.app"),
                           ("local.spoolup.account", "Account")):
        root = cache / folder
        check_path(root, home)
        if not root.exists():
            continue
        for child in root.iterdir():
            if child.name == portable.NAME and not keep_image:
                check_path(child, home)
                if not child.is_file():
                    raise Stop("Unexpected image cache layout.")
                targets[child] = "Downloaded OctoPi image"
            elif re.fullmatch("[0-9a-f]{16}", child.name):
                check_path(child / helper, home)
                if child.is_dir() and {p.name for p in child.iterdir()} == {helper}:
                    targets[child] = "Compiled Mac helpers"

    profile = access.directory(host)
    check_path(profile, home)
    known = home / ".ssh/known_hosts"
    edit = None
    if profile.exists():
        access.checked_profile(host)
        for item in profile.iterdir():
            if item.name not in PROFILE:
                raise Stop("Unexpected files in the managed SSH profile.")
            access.check_owner(item)
        targets[profile] = "Saved OctoPi profile (managed SSH key pair and pairing records)"
        # Only legacy profiles used the shared OpenSSH trust file.
        if not (profile / "known_hosts").exists() and not (profile / "pairing").exists():
            check_path(known, home)
            if known.exists():
                if not known.is_file() or known.stat().st_uid != os.getuid():
                    raise Stop("Unexpected SSH trust file.")
                original = known.read_bytes()
                name = (host + ".local").encode()
                kept = b"".join(line for line in original.splitlines(keepends=True)
                                if line.split()[:1] != [name])
                if kept != original:
                    edit = (known, original, kept)
    return targets, edit, keychain(host, "find"), codex_registration(home)


def confirm(message):
    script = """
    on run argv
        display dialog (item 1 of argv) with title "Reset SpoolUp test" buttons {"Cancel", "Reset Test"} default button "Cancel" cancel button "Cancel" with icon caution
    end run
    """
    result = subprocess.run(["/usr/bin/osascript", "-e", script, message],
                            stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode and b"(-128)" not in result.stderr:
        raise Stop("Could not show the Mac confirmation.")
    return result.returncode == 0


def reset(host, keep_image, apply):
    before = plan(host, keep_image)
    targets, edit, login, registration = before
    labels = list(dict.fromkeys(targets.values()))
    if registration:
        labels.append("SpoolUp MCP registration in Codex")
    if edit:
        labels.append("Exact legacy SSH entry for " + host + ".local")
    if login:
        labels.append("Saved OctoPrint admin login in Keychain")
    if not labels:
        print("No matching local test files or credentials found.")
        return
    message = f"Permanently remove from this Mac for {host}.local?\n\n" + "\n".join(
        "• " + label for label in labels)
    message += "\n\nYou may lose access to the existing Pi. The Pi and SD card stay unchanged."
    print(message, flush=True)
    if not apply:
        print("Preview only. Run again with --apply for local confirmation.")
        return
    if not confirm(message):
        print("Cancelled. Nothing removed.")
        return
    if plan(host, keep_image) != before:
        raise Stop("Test state changed during confirmation. Preview again.")
    if registration:
        subprocess.run([registration[0], "mcp", "remove", "spoolup"],
                       check=True, capture_output=True, timeout=15)
        if codex_registration(Path.home()):
            raise Stop("Codex still lists SpoolUp. Local credentials and files were preserved.")
    if login and not keychain(host, "delete"):
        raise Stop("Keychain item changed. Preview again.")
    if edit:
        known, original, kept = edit
        with tempfile.TemporaryDirectory(dir=known.parent) as tmp:
            replacement = Path(tmp) / "known_hosts"
            replacement.write_bytes(kept)
            replacement.chmod(0o600)
            if known.read_bytes() != original:
                raise Stop("SSH trust file changed. Preview again.")
            os.replace(replacement, known)
    for path in targets:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    if any(plan(host, keep_image)):
        raise Stop("Reset incomplete. Preview again.")
    print(f"Local test reset verified. No saved profile or login for {host}.local.")


def main():
    parser = argparse.ArgumentParser(prog="./reset-test", description=__doc__, allow_abbrev=False)
    parser.add_argument("--hostname", default="octopi", help="Managed hostname without .local")
    parser.add_argument("--keep-image", action="store_true", help="Reuse the OctoPi download")
    parser.add_argument("--apply", action="store_true", help="Ask for local approval to delete")
    args = parser.parse_args()
    if sys.platform != "darwin" or os.geteuid() == 0:
        parser.error("Run as your normal Mac user.")
    try:
        reset(portable.hostname(args.hostname), args.keep_image, args.apply)
    except Stop as exc:
        print(exc, file=sys.stderr)
        return 1
    except (ValueError, OSError, subprocess.SubprocessError):
        print("Reset stopped. Check file ownership and permissions, then preview again.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
