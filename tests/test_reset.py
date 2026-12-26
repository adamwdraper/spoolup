import io
import json
import subprocess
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
        self.codex = patch.object(reset.shutil, "which", return_value=None)
        self.which = self.codex.start()
        self.addCleanup(self.codex.stop)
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

    def mcp_fixture(self):
        self.which.return_value = "codex"
        self.mcp = self.home / ".local/share/spoolup/mcp"
        (self.mcp / "bin").mkdir(parents=True)
        (self.mcp / "pyvenv.cfg").touch()
        (self.mcp / "bin/spoolup-mcp").touch()
        self.command = str(self.mcp / "bin/spoolup-mcp")
        self.removed = False

    def native(self, cmd, **kwargs):
        if cmd == ["codex", "mcp", "remove", "spoolup"]:
            self.removed = True
            return subprocess.CompletedProcess(cmd, 0)
        self.assertEqual(cmd, ["codex", "mcp", "get", "spoolup", "--json"])
        if self.removed:
            return subprocess.CompletedProcess(cmd, 1, "", "No MCP server named 'spoolup' found.")
        data = {"transport": {"type": "stdio", "command": self.command, "args": []}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(data), "")

    def test_full_reset_clears_mcp_and_returns_to_first_contact(self):
        from spoolup import provision, status

        self.mcp_fixture()
        access.publish(self.profile / "known_hosts", "fixture")
        with patch.object(reset.subprocess, "run", side_effect=self.native):
            reset.reset("octopi", False, False)
            self.assertIn("Saved OctoPi profile", self.output.getvalue())
            self.assertIn("registration in Codex", self.output.getvalue())
            self.assertNotIn(self.command, self.output.getvalue())
            reset.confirm.return_value = False
            reset.reset("octopi", False, True)
            self.assertFalse(self.removed)
            self.assertTrue(self.mcp.exists() and provision.existing("octopi") and self.login)
            reset.confirm.return_value = True
            reset.reset("octopi", False, True)
            self.assertTrue(self.removed)
            self.assertFalse(self.mcp.exists() or provision.existing("octopi") or self.login)
            self.assertTrue(self.other.exists())
            facts = {"installation": {}}
            status.managed("octopi", False, facts)
            self.assertIs(facts["installation"]["managed_profile"], False)
            reset.reset("octopi", False, True)
            self.assertEqual(reset.confirm.call_count, 2)

    def test_changed_registration_stops_before_deletion(self):
        self.mcp_fixture()
        def change(message):
            self.command = "another-server"
            return True
        reset.confirm.side_effect = change
        with patch.object(reset.subprocess, "run", side_effect=self.native), self.assertRaises(reset.Stop):
            reset.reset("octopi", False, True)
        self.assertFalse(self.removed)
        self.assertTrue(self.mcp.exists() and self.profile.exists() and self.login)

    def test_unexpected_environment_contents_are_preserved(self):
        self.mcp_fixture()
        (self.mcp / "personal").touch()
        with self.assertRaises(reset.Stop):
            reset.reset("octopi", False, True)
        reset.confirm.assert_not_called()
        self.assertTrue(self.mcp.exists() and self.login)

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
