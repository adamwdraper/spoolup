import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from spoolup import access, macos, pairing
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
            script = first_boot("octopi", ("IEEE", "password", "US"))().script
        self.assertIn(key, script)
        self.assertNotIn("PRIVATE KEY", script)
        self.assertIn("AuthenticationMethods publickey", script)
        self.assertTrue(script.startswith("#!/bin/bash\n"))
        subprocess.run(["/bin/bash", "-n"], input=script, text=True, check=True)

    def test_pair_new_card_and_reject_replacement(self):
        import hmac

        secret = "ab" * 32
        host = "workshop"
        folder = access.directory(host)
        key = access.provision(host)
        access.publish(folder / "pairing", secret)
        tag = hmac.digest(bytes.fromhex(secret), key.split()[1].encode(), "sha256").hex()
        scan = f"# workshop.local:22 SSH-2.0-OpenSSH_9.2 SpoolUp-{tag}\nworkshop.local {key}\n"
        with self.assertRaises(pairing.PairingError):
            pairing.options(host)
        with patch("subprocess.run", return_value=Mock(stdout=scan.encode(), stderr=b"")):
            options = pairing.options(host, allow_pairing=True)
        self.assertIn("StrictHostKeyChecking=yes", options)
        self.assertIn("GlobalKnownHostsFile=none", options)
        effective = subprocess.check_output(
            ["/usr/bin/ssh", "-G", "-F", str(folder / "config"), *options, host],
            stderr=subprocess.DEVNULL, text=True,
        )
        self.assertIn("globalknownhostsfile none", effective)
        trust = [line.split()[1:] for line in effective.splitlines()
                 if line.startswith("userknownhostsfile ")]
        self.assertEqual(len(trust), 1)
        self.assertEqual(len(trust[0]), 1)
        self.assertTrue(trust[0][0].endswith("/.ssh/octopi-setup/workshop/known_hosts"))
        self.assertFalse((folder / "pairing").exists())
        self.assertEqual(pairing.options(host), options)
        original = (folder / "known_hosts").read_text()
        self.assertEqual(original, f"workshop.local {key}\n")
        other = access.provision("other")
        changed = scan.replace(key, other)
        for bad in (changed, scan.replace(tag, "0" * 64), scan.splitlines()[1]):
            with self.assertRaises(pairing.PairingError):
                pairing.verified_key(bad.encode(), secret)
        new_tag = hmac.digest(bytes.fromhex(secret), other.split()[1].encode(), "sha256").hex()
        access.publish(folder / "pairing", secret)
        with patch("subprocess.run", return_value=Mock(stdout=changed.replace(tag, new_tag).encode(), stderr=b"")):
            with self.assertRaises(pairing.PairingError):
                pairing.options(host, allow_pairing=True)
        self.assertEqual((folder / "known_hosts").read_text(), original)

    @patch("spoolup.macos.engine")
    @patch("spoolup.macos.verify")
    @patch("spoolup.macos.card")
    def test_pairing_write_boundary(self, card, verify, engine):
        host = "workshop"
        folder = access.directory(host)
        target = macos.Card("disk9", "fixture", 10, 88)
        card.return_value = target
        with patch("spoolup.__main__.password_hash", return_value="fixture"):
            boot = first_boot(host)()
        pending = folder / "pairing"
        self.assertFalse(pending.exists())
        self.assertEqual(pairing.options(host), [])
        access.publish(pending, "previous")
        initial = set(folder.iterdir())

        def write():
            macos.write("image", target, lambda: boot, target, report=lambda *_: None)

        with patch("spoolup.macos.subprocess.Popen") as launch:
            card.side_effect = [target, None]
            with self.assertRaises(macos.WriteFailure):
                write()
            launch.assert_not_called()
            self.assertEqual(pending.read_text(), "previous")
            card.side_effect = None
            launch.side_effect = OSError()
            with self.assertRaises(macos.WriteFailure):
                write()
            self.assertEqual(pending.read_text(), "previous")
            launch.side_effect = None
            proc = launch.return_value.__enter__.return_value
            for line, status in [("Authorization cancelled", 1), ("Verification failed", 1),
                                 ("Verifying: [---] 100 %", 0)]:
                proc.stdout, proc.returncode = [line], status
                with self.assertRaises(macos.WriteFailure):
                    write()
                self.assertEqual(pending.read_text(), "previous")
                self.assertEqual(set(folder.iterdir()), initial)

            pending.unlink()
            access.publish(folder / "known_hosts", "fixture")
            proc.stdout, proc.returncode = ["Authorization cancelled"], 1
            with self.assertRaises(macos.WriteFailure):
                write()
            self.assertFalse(pending.exists())
            self.assertIn("StrictHostKeyChecking=yes", pairing.options(host))

            proc.stdout, proc.returncode = ["Write successful."], 0
            with patch("spoolup.macos.disks", side_effect=OSError()):
                with self.assertRaises(macos.WriteFailure) as failure:
                    write()
            self.assertEqual(failure.exception.code, "ejection_unconfirmed")
            self.assertTrue(pending.read_text() == boot.secret)
            self.assertEqual(pending.stat().st_mode & 0o777, 0o600)
            self.assertEqual((folder / "known_hosts").read_text(), "fixture")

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
