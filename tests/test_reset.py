import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from spoolup import access, portable, reset_test as reset


class ResetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "checkout"
        self.root.mkdir()
        self.login = True
        self.output = io.StringIO()
        output = redirect_stdout(self.output)
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        for ctx in (patch.object(Path, "home", return_value=self.home),
                    patch.object(reset, "ROOT", self.root),
                    patch.object(reset, "keychain", side_effect=self.keychain),
                    patch.object(reset, "confirm", return_value=True)):
            ctx.start()
            self.addCleanup(ctx.stop)
        self.profile = access.directory("octopi")
        self.profile.mkdir(parents=True, mode=0o700)
        self.profile.parent.chmod(0o700)
        access.publish(self.profile / "config", access.config("octopi"))
        access.publish(self.profile / "id_ed25519", "fixture-private")
        self.other = self.profile.parent / "workshop"
        self.other.mkdir()
        self.known = self.home / ".ssh/known_hosts"
        self.known.write_bytes(b"octopi.local fixture\nworkshop.local other\n")
        self.image = self.home / "Library/Caches/local.octopi.setup" / portable.NAME
        self.image.parent.mkdir(parents=True)
        self.image.touch()
        self.helper = self.image.parent / ("a" * 16)
        (self.helper / "OctoPi Wi-Fi.app").mkdir(parents=True)
        self.extra = self.image.parent / "unrelated"
        self.extra.touch()

    def keychain(self, host, operation):
        self.assertEqual(host, "octopi")
        found = self.login
        if operation == "delete":
            self.login = False
        return found

    def test_preview_and_cancel(self):
        reset.reset("octopi", False, False)
        reset.confirm.assert_not_called()
        reset.confirm.return_value = False
        reset.reset("octopi", False, True)
        self.assertTrue(self.login and self.image.exists() and self.profile.exists())
        self.assertNotIn("fixture-private", self.output.getvalue())

    def test_reset_and_repeat(self):
        venv = self.root / ".venv"
        venv.mkdir()
        (venv / "pyvenv.cfg").touch()
        with patch.object(reset.subprocess, "run") as git:
            git.return_value.stdout = b""
            reset.reset("octopi", False, True)
        self.assertFalse(self.login or self.image.exists() or self.profile.exists())
        self.assertFalse(venv.exists() or self.helper.exists())
        self.assertTrue(self.other.exists() and self.extra.exists())
        self.assertEqual(self.known.read_bytes(), b"workshop.local other\n")
        reset.reset("octopi", False, True)
        reset.confirm.assert_called_once()

    def test_keep_download_and_shared_trust_for_paired_pi(self):
        access.publish(self.profile / "known_hosts", "fixture")
        original = self.known.read_bytes()
        reset.reset("octopi", True, True)
        self.assertTrue(self.image.exists())
        self.assertEqual(self.known.read_bytes(), original)
        self.assertFalse(self.profile.exists())

    def test_unexpected_profile_file(self):
        (self.profile / "other").touch()
        with self.assertRaises(reset.Stop):
            reset.reset("octopi", False, True)
        self.assertTrue(self.login and self.image.exists())

    def test_symlink(self):
        (self.root / "build").symlink_to(self.other)
        with self.assertRaises(reset.Stop):
            reset.reset("octopi", False, True)
        self.assertTrue(self.other.exists() and self.login)

    def test_trust_change_during_review(self):
        def change(message):
            self.known.write_bytes(b"other new\n")
            return True
        reset.confirm.side_effect = change
        with self.assertRaises(reset.Stop):
            reset.reset("octopi", False, True)
        self.assertTrue(self.profile.exists() and self.login)
        self.assertEqual(self.known.read_bytes(), b"other new\n")
