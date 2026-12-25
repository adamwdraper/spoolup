import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from spoolup import macos, portable
from spoolup.__main__ import first_boot


class Tests(unittest.TestCase):
    def test_absent_and_invalid_media(self):
        with patch.object(macos, "disks", return_value={"AllDisksAndPartitions": []}), patch.object(macos, "plist", return_value=[]):
            with self.assertRaises(macos.NoSDCard):
                macos.card()
        disks = {"AllDisksAndPartitions": [{"DeviceIdentifier": "disk8"}]}
        tokens = [{"BSD Name": "disk8", "IORegistryEntryID": 123}]
        with patch.object(macos, "disks", return_value=disks), patch.object(
            macos, "plist", side_effect=[tokens, {"BusProtocol": "Secure Digital", "WritableMedia": False}]
        ):
            with self.assertRaises(ValueError) as error:
                macos.card()
            self.assertNotIsInstance(error.exception, macos.NoSDCard)

    def test_password_hash(self):
        from spoolup.__main__ import password_hash
        from passlib.hash import sha512_crypt

        with patch("subprocess.run") as run:
            hashed = password_hash("fixture-password")
            run.assert_not_called()
        self.assertTrue(sha512_crypt.verify("fixture-password", hashed))
        self.assertTrue(hashed.startswith("$6$"))

    def test_interactive_display_modes(self):
        from spoolup import __main__ as cli

        with patch.object(cli.sys, "platform", "darwin"), patch.object(
            cli.sys.stdin, "isatty", return_value=True
        ), patch.object(cli.sys.stdout, "isatty", return_value=True), patch.object(
            cli, "ui"
        ), patch.object(cli, "startup", return_value=0) as startup:
            with patch.dict("sys.modules", {"spoolup.wizard": unittest.mock.Mock()}) as modules:
                self.assertEqual(cli.main(["--wizard"]), 0)
                modules["spoolup.wizard"].Wizard.return_value.run.assert_called_once_with()
                startup.assert_not_called()
            self.assertEqual(cli.main(["--inline"]), 0)
            startup.assert_called_once_with()
            self.assertEqual(cli.main(["--plain"]), 0)
            self.assertEqual(startup.call_count, 2)
            with patch.object(cli, "install", return_value=0) as install:
                self.assertEqual(cli.main(["--inline", "install"]), 0)
                install.assert_called_once_with(None)

    def test_address(self):
        self.assertEqual(portable.address("Office"), "office.local")
        self.assertEqual(portable.address("192.168.1.10"), "192.168.1.10")
        for bad in ("https://evil.example", "10.0.0.1/path", "127.0.0.1", "8.8.8.8"):
            with self.assertRaises(ValueError):
                portable.address(bad)

    def test_page(self):
        self.assertIsNone(portable.identify(b"OctoPrint blog"))
        self.assertTrue(
            portable.identify(
                b'<html data-octoprint-version="2"><div class="octoprint-container">'
            )
        )

    def test_reject_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "wrong.img"
            f.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                portable.verify(f)

    def test_cancel(self):
        with self.assertRaises(ValueError):
            macos.write(None, macos.Card("disk4", "SD", 10, 23), "", "")

    @patch("spoolup.macos.engine")
    @patch("spoolup.macos.verify")
    @patch("spoolup.macos.card", return_value=macos.Card("disk4", "SD", 10, 24))
    @patch("spoolup.macos.subprocess.Popen")
    def test_swap(self, popen, *unused):
        with self.assertRaisesRegex(ValueError, "changed"):
            macos.write(
                None,
                macos.Card("disk4", "SD", 10, 23),
                "",
                macos.Card("disk4", "SD", 10, 23),
            )
        popen.assert_not_called()

    @patch("spoolup.macos.engine")
    @patch("spoolup.macos.verify")
    @patch("spoolup.macos.disks", return_value={"AllDisks": []})
    @patch("spoolup.macos.card", return_value=macos.Card("disk9", "SD", 10, 88))
    @patch("spoolup.macos.subprocess.Popen")
    def test_mock_engine(self, popen, card, *unused):
        def broken_script():
            raise ValueError("private-path")
        with self.assertRaises(macos.WriteFailure) as failure:
            macos.write("image", card.return_value, broken_script, card.return_value)
        self.assertEqual(failure.exception.code, "prepare_first_boot")
        self.assertNotIn("private-path", str(failure.exception))
        popen.assert_not_called()
        p = popen.return_value.__enter__.return_value
        p.stdout = ["Writing: [->] 20 %", "Verifying: [---] 100 %"]
        p.returncode = 0
        with self.assertRaisesRegex(ValueError, "completion message was missing"):
            macos.write("image", card.return_value, "synthetic", card.return_value)
        p.returncode = 1
        original = p.stdout
        p.stdout = ["Error: the privileged helper is not available."]
        with self.assertRaisesRegex(ValueError, "device authorization"):
            macos.write("image", card.return_value, "synthetic", card.return_value)
        p.stdout = original
        p.returncode = 0
        p.stdout.append("\x1b[0KWrite successful.\n")
        macos.write("image", card.return_value, "synthetic", card.return_value)
        self.assertEqual(
            popen.call_args.kwargs["env"]["RPI_IMAGER_USE_LEGACY_AUTHOPEN"], "1"
        )
        self.assertEqual(popen.call_count, 3)
        args = popen.call_args.args[0]
        self.assertEqual(args[0], macos.ENGINE)
        self.assertNotIn("--disable-verify", args)
        self.assertNotIn("--enable-writing-system-drives", args)
        p.stdout = ["Authorization cancelled by user"]
        p.returncode = 1
        with self.assertRaisesRegex(ValueError, "declined"):
            macos.write("image", card.return_value, "synthetic", card.return_value)
        self.assertEqual(popen.call_count, 4)
        self.assertNotIn("synthetic", args)
        self.assertFalse(Path(args[args.index("--first-run-script") + 1]).exists())

    @patch(
        "spoolup.access.provision",
        return_value="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43,
    )
    @patch("spoolup.__main__.password_hash", return_value="test-hash")
    def test_secret_handling(self, _, provision):
        render = first_boot("octopi", ("IEEE", "password", "US"))
        provision.assert_not_called()
        result = render().script
        self.assertIn(
            "f42c6fc52df0ebef9ebb4b90b38a5f902e83fe1b135a70e23aed762e9710a12e", result
        )
        self.assertNotIn("hidden", result)
        self.assertNotIn("password", result)
        with self.assertRaises(ValueError):
            first_boot("x;echo")


class WelcomeTests(unittest.TestCase):
    @patch("spoolup.__main__.sys.platform", "darwin")
    @patch("spoolup.macos.engine")
    @patch("spoolup.macos.discovery_ready", return_value=True)
    @patch("spoolup.macos.card")
    @patch("spoolup.__main__.ui.welcome")
    @patch("spoolup.__main__.install")
    def test_retry(self, install, welcome, card, *unused):
        from spoolup.__main__ import startup

        target = macos.Card("disk4", "demo", 127865454592, 124)
        card.side_effect = [ValueError("Insert a card"), target]
        with patch("builtins.input", side_effect=["find", "", ""]):
            startup()
        self.assertEqual([c.args[1] for c in welcome.call_args_list], [False, True])
        install.assert_called_once_with(None, target)

    @patch("spoolup.__main__.preflight")
    @patch("spoolup.__main__.find", return_value=0)
    def test_find_without_card(self, find, preflight):
        from spoolup.__main__ import main

        self.assertEqual(main(["find"]), 0)
        find.assert_called_once_with("octopi", 0)
        preflight.assert_not_called()
