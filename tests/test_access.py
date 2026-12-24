import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from spoolup import access, macos
from spoolup.__main__ import first_boot


@unittest.skipUnless(Path("/usr/bin/ssh-keygen").exists(), "Needs OpenSSH")
class InstallerAccess(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def test_isolation(self):
        folder = access.directory("octopi")
        self.assertFalse(folder.exists())
        key = access.provision("octopi")
        self.assertEqual(key, access.provision("octopi"))
        self.assertNotEqual(key, access.provision("workshop"))
        self.assertEqual(0o700, folder.stat().st_mode & 0o777)
        self.assertEqual(0o600, (folder / "id_ed25519").stat().st_mode & 0o777)
        self.assertFalse((self.home / ".ssh/config").exists())
        profile = subprocess.check_output(
            ["/usr/bin/ssh", "-G", "-F", str(folder / "config"), "octopi"],
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.assertIn("hostname octopi.local", profile)
        self.assertIn("identityfile ~/.ssh/octopi-setup/octopi/id_ed25519", profile)
        self.assertIn("identitiesonly yes", profile)
        with patch("spoolup.__main__.password_hash", return_value="test-hash"):
            script = first_boot("octopi", ("IEEE", "password", "US"))()
        self.assertIn(key, script)
        self.assertNotIn("PRIVATE KEY", script)
        self.assertIn("AuthenticationMethods publickey", script)
        self.assertTrue(script.startswith("#!/bin/bash\n"))
        subprocess.run(["/bin/bash", "-n"], input=script, text=True, check=True)

    def test_refuse_replacement(self):
        access.provision("octopi")
        path = access.directory("octopi") / "id_ed25519"
        ident = path.stat().st_ino
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            access.provision("octopi")
        self.assertEqual(ident, path.stat().st_ino)
        with self.assertRaises(ValueError):
            access.provision("../outside")

    def test_auto_profile(self):
        access.provision("workshop")
        with patch("spoolup.access.subprocess.call", return_value=0) as call:
            access.connect(None, [])
            self.assertEqual(call.call_args.args[0][-1], "workshop")
        access.provision("second")
        with self.assertRaises(ValueError):
            access.connect(None, [])

    def test_cancel(self):
        deferred = Mock()
        with self.assertRaises(ValueError):
            macos.write(None, macos.Card("disk9", "test", 999, 1), deferred, "")
        deferred.assert_not_called()
        self.assertFalse((self.home / ".ssh").exists())
