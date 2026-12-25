"""Checkout launcher. Only installation modes may prepare local dependencies."""

import os
import subprocess
import sys
from pathlib import Path

from spoolup.__main__ import PASSLIB_VERSION, main


def bootstrap(interactive):
    """Restart once in the checkout venv, before any setup or approvals."""
    launcher = Path(__file__).resolve()
    env = launcher.parent / ".venv"
    python = env / "bin/python"
    if env.is_symlink() or (env.exists() and not (env / "pyvenv.cfg").is_file()):
        raise ValueError("Unexpected environment")
    options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=True, timeout=180)
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(env)], **options)
    # The agent only needs the password hasher. Interactive modes also use
    # Rich and Textual, installed from the project's requirements.
    requirement = str(launcher.parent) if interactive else f"passlib=={PASSLIB_VERSION}"
    subprocess.run([str(python), "-m", "pip", "--require-virtualenv", "--disable-pip-version-check",
                    "--no-input", "install", requirement], **options)
    os.execve(python, [str(python), str(launcher), *sys.argv[1:]],
              dict(os.environ, SPOOLUP_RESTARTED="1"))


if __name__ == "__main__":
    restarted = os.environ.pop("SPOOLUP_RESTARTED", None)
    raise SystemExit(main(bootstrap=None if restarted else bootstrap))
