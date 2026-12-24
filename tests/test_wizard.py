import socket
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from spoolup import macos, portable

try:
    from textual.widgets import Input, Select

    from spoolup.wizard import Wizard
except ModuleNotFoundError:
    Wizard = None


@unittest.skipIf(Wizard is None, "Textual required")
class WizardTests(unittest.IsolatedAsyncioTestCase):
    async def test_responsive_wordmark(self):
        app = Wizard(lambda: ([], None), None)
        async with app.run_test(size=(80, 24)) as pilot:
            for width, height, logo in [(80, 24, "███████╗"), (50, 18, "S P O O L U P")]:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                screen = "\n".join(
                    row.text for row in app.screen._compositor.render_strips()
                )
                self.assertIn(logo, screen)
                self.assertIn("Get Started →", screen)
                self.assertIn("Ctrl+C", screen)

    async def test_walkthrough(self):
        card = macos.Card("disk8", "test", 128000000000, 111)
        app = Wizard(
            lambda: ([("✓", "Reader available")], card), Mock(return_value="fixture")
        )

        def rendered():
            return "\n".join(row.text for row in app.screen._compositor.render_strips())

        def field(name, value):
            app.query_one("#" + name, Input).value = value

        def mockwrite(image, target, script, approval, update):
            update("Writing", 58)
            update("Verifying", 100)

        with (
            patch.object(macos, "write", side_effect=mockwrite) as writer,
            patch.object(portable, "prepare", return_value=Path("test.img")),
            patch.object(portable, "inspect", return_value="OctoPrint dashboard"),
            patch.object(socket, "getaddrinfo", side_effect=socket.gaierror()),
            patch.object(socket, "gethostbyname", return_value="192.168.1.5"),
        ):
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.pause()
                self.assertIn("Get Started", rendered())
                await pilot.press("enter")
                self.assertEqual(app.step, 1)
                await pilot.press("enter")
                self.assertEqual(app.step, 2)
                field("host", "workshop")
                self.assertFalse(list(app.query("#password, #user, #key, #advanced")))
                app.query_one("#network", Select).value = "lan"
                await pilot.pause()
                self.assertIn("http://workshop.local", rendered())
                self.assertNotIn("private-value", rendered())
                self.assertFalse(app.query_one("#wifi").display)
                await pilot.click("#prepare")
                await pilot.pause(0.25)
                self.assertEqual(app.step, 3, rendered())
                self.assertIn("Install", rendered())
                self.assertEqual(app.focused.id, "edit")
                self.assertFalse(list(app.query("#phrase, #consent")))
                writer.assert_not_called()
                await pilot.click("#install")
                await pilot.pause(0.35)
                writer.assert_called_once()
                self.assertEqual(writer.call_args.args[3], card)
                self.assertEqual(app.step, 6, rendered())
                self.assertIn("192.168.1.5", rendered())
                self.assertIn("Open OctoPrint", rendered())

    async def test_welcome_only_offers_setup(self):
        app = Wizard(lambda: ([("!", "No card")], None), None)
        async with app.run_test(size=(60, 22)) as pilot:
            self.assertFalse(list(app.query("#existing")))
            await pilot.press("enter")
            self.assertEqual(app.step, 1)

    async def test_wifi_once(self):
        card = macos.Card("disk8", "test", 128000000000, 111)
        build = Mock(return_value="fixture")
        with (
            patch.object(portable, "region_hint", return_value="US"),
            patch.object(portable, "prepare", return_value=Path("test.img")),
            patch.object(socket, "getaddrinfo", side_effect=socket.gaierror()),
        ):
            app = Wizard(lambda: ([("✓", "Reader")], card), build)
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.press("enter", "enter")
                self.assertFalse(list(app.query("#advanced")))
                self.assertEqual(app.val("country"), "US")
                self.assertEqual(len(app.query("#wifiAgain")), 0)
                for name, value in [("ssid", "Example"), ("wifiPass", "testwifi")]:
                    app.query_one("#" + name, Input).value = value
                app.query_one("#country", Input).value = "ca"
                await pilot.click("#prepare")
                await pilot.pause(0.25)
                self.assertEqual(app.step, 3)
                self.assertEqual(build.call_args.args[1], ("Example", "testwifi", "CA"))
                self.assertIn("Country CA", str(app.query_one("#summary").content))

    async def test_import_and_fallback(self):
        from spoolup import wifi

        card = macos.Card("disk8", "test", 128000000000, 111)
        app = Wizard(lambda: ([("✓", "Reader")], card), Mock(return_value="fixture"))
        with patch.object(
            wifi,
            "request",
            side_effect=[
                wifi.Network(),
                wifi.Network("Garden"),
                wifi.Network("Garden", "a" * 64),
            ],
        ) as request:
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.press("enter", "enter")
                request.assert_not_called()
                await pilot.click("#importWifi")
                await pilot.pause(0.25)
                self.assertEqual(app.val("ssid"), "")
                self.assertTrue(app.query_one("#wifiPass").parent.display)
                await pilot.click("#importWifi")
                await pilot.pause(0.25)
                self.assertEqual(app.val("ssid"), "Garden")
                self.assertTrue(app.query_one("#wifiPass").parent.display)
                await pilot.click("#importWifi")
                await pilot.pause(0.25)
                self.assertFalse(app.query_one("#wifiPass").parent.display)
                self.assertNotIn("a" * 64, repr(app.imported))
                app.query_one("#ssid", Input).value = "Different"
                await pilot.pause()
                self.assertEqual(app.imported.psk, "")
                self.assertTrue(app.query_one("#wifiPass").parent.display)

    async def test_imported_key_bound_to_ssid(self):
        from spoolup import wifi
        from spoolup.__main__ import first_boot

        key = wifi.Network("Garden", "a" * 64)
        with self.assertRaises(ValueError):
            first_boot("octopi", ("Other", key, "US"))
        with (
            patch(
                "spoolup.access.provision",
                return_value="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43,
            ),
            patch("spoolup.__main__.password_hash", return_value="fixture"),
        ):
            self.assertIn("a" * 64, first_boot("octopi", ("Garden", key, "US"))())
