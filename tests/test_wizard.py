import socket
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from spoolup import macos, portable

try:
    from textual.widgets import Input, Select

    from spoolup.wizard import Wizard, status_rows
except ModuleNotFoundError:
    Wizard = None


@unittest.skipIf(Wizard is None, "Textual required")
class WizardTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        image = patch.object(portable, "prepare", return_value=Path("test.img"))
        engine = patch.object(macos, "engine")
        self.image = image.start()
        self.engine = engine.start()
        self.addCleanup(image.stop)
        self.addCleanup(engine.stop)

    def test_status_colors(self):
        from rich.console import Console

        rows = status_rows([("✓", "Verified"), ("!", "Check card"), ("○", "Pending")])
        console = Console()
        for line, color in zip(rows.split(), ["#62e5bc", "#ffbb83", None]):
            for offset in (0, len(line) - 1):
                style = line.get_style_at_offset(console, offset)
                self.assertEqual(style.color.name if style.color else None, color)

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
                self.assertNotIn("Ctrl+C", screen)
                start = app.query_one("#start")
                self.assertEqual(start.region.height, 3)
                self.assertLessEqual(start.region.bottom, height)
                await pilot.hover("#start")
                self.assertEqual(start.styles.pointer, "pointer")

    async def test_walkthrough(self):
        card = macos.Card("disk8", "test", 128000000000, 111)
        app = Wizard(
            lambda: ([("✓", "Reader available"), ("✓", "Card available")], card),
            Mock(return_value="fixture"),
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
                self.assertIn("S P O O L U P", rendered())
                self.assertNotIn("STEP", rendered())
                self.assertNotIn("Ctrl+C", rendered())
                self.assertEqual(app.step, 9)
                await pilot.click("#customize")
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
                self.assertIn("Erase & Install", rendered())
                self.assertIn("/dev/disk8", rendered())
                self.assertIn("test  ·  128.0 GB", rendered())
                self.assertIn("workshop.local", rendered())
                self.assertNotIn(".ssh", rendered())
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

    async def test_auto_detect_card(self):
        missing = ([("✓", "Reader available"), ("○", "SD card not detected")], None)
        card = macos.Card("disk8", "test", 128000000000, 111)
        ready = ([("✓", "Card ready")], card)
        checks = Mock(side_effect=[missing, missing, ready, ready])
        app = Wizard(checks, None)
        async with app.run_test(size=(50, 18)) as pilot:
            checks.assert_not_called()
            await pilot.press("enter")
            self.assertFalse(list(app.query("#insert Button")))
            await pilot.press("escape")
            await pilot.pause(1.2)
            self.assertEqual(checks.call_count, 1)
            self.assertEqual(app.step, 0)
            await pilot.press("enter")
            self.assertTrue(app.query_one("#insert").display)
            await pilot.pause(1.3)
            self.assertEqual(app.target, card)
            self.image.assert_called_once()
            self.engine.assert_not_called()
            self.assertEqual(app.step, 9)

    async def test_card_change_and_image_retry(self):
        first = macos.Card("disk8", "first", 128000000000, 111)
        other = macos.Card("disk8", "other", 128000000000, 112)
        ready = ([("✓", "Other card")], other)
        checks = Mock(side_effect=[([("✓", "First card")], first), ready, ready, ready, ready])
        self.image.side_effect = [Path("first.img"), ValueError("checksum mismatch"), Path("test.img")]
        app = Wizard(checks, None)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("enter")
            self.assertIsNone(app.target)
            self.assertEqual(app.step, 1)
            await pilot.pause(0.3)
            await pilot.press("enter")
            self.assertEqual(app.step, 1)
            self.assertTrue(app.query_one("#error").display)
            await pilot.pause(0.3)
            await pilot.press("enter")
            self.assertEqual(app.step, 9)
            self.assertEqual(self.image.call_count, 3)
            self.assertEqual(app.target, other)

    @patch.object(portable, "region_hint", return_value="US")
    async def test_current_wifi_to_review(self, _region):
        from spoolup import wifi

        card = macos.Card("disk8", "test", 128000000000, 111)
        network = wifi.Network("Example Studio Network Upstairs", "a" * 64)
        build = Mock(return_value="fixture")
        app = Wizard(lambda: ([("✓", "Card ready")], card), build)
        with (
            patch.object(wifi, "request", return_value=network) as request,
            patch.object(socket, "getaddrinfo", side_effect=socket.gaierror()),
            patch.object(macos, "write") as writer,
        ):
            async with app.run_test(size=(50, 18)) as pilot:
                await pilot.press("enter")
                request.assert_not_called()
                self.assertEqual(app.focused.id, "currentWifi")
                self.assertLessEqual(app.query_one("#customize").region.bottom, 18)
                await pilot.press("enter")
                await pilot.pause()
                build.assert_called_once_with("octopi", ("Example Studio Network Upstairs", network, "US"))
                self.assertEqual(app.step, 3)
                self.assertEqual(app.focused.id, "edit")
                self.assertLessEqual(app.query_one("#install").region.bottom, 18)
                self.assertEqual(app.query_one("#frame").max_scroll_y, 0)
                for width, height in [(50, 18), (80, 24)]:
                    await pilot.resize_terminal(width, height)
                    await pilot.pause()
                    frame = app.query_one("#frame")
                    self.assertFalse(frame.has_class("landing"))
                    self.assertEqual(frame.max_scroll_y, 0)
                    self.assertEqual(app.query_one("#reviewNetwork").region.height, 1)
                    for selector in ("#summary", "#heading", "#reviewHost"):
                        region = app.query_one(selector).region
                        self.assertEqual(2 * region.x + region.width, width)
                writer.assert_not_called()

    async def test_current_wifi_missing_region(self):
        from spoolup import wifi

        card = macos.Card("disk8", "test", 128000000000, 111)
        build = Mock()
        with (
            patch.object(portable, "region_hint", return_value=""),
            patch.object(wifi, "request", return_value=wifi.Network("Garden", "a" * 64)),
        ):
            app = Wizard(lambda: ([("✓", "Card ready")], card), build)
            async with app.run_test(size=(80, 24)) as pilot:
                await pilot.press("enter", "enter")
                await pilot.pause()
                self.assertEqual(app.step, 2)
                self.assertEqual(app.val("country"), "")
                self.assertIn("two-letter Wi-Fi country", str(app.query_one("#error").content))
                build.assert_not_called()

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
                await pilot.press("enter")
                await pilot.click("#customize")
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
                self.assertIn("Example  ·  CA", str(app.query_one("#reviewNetwork").content))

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
                await pilot.press("enter")
                request.assert_not_called()
                await pilot.click("#currentWifi")
                await pilot.pause(0.25)
                self.assertEqual(app.val("ssid"), "")
                self.assertTrue(app.query_one("#wifiPass").parent.display)
                await pilot.click("#importWifi")
                await pilot.pause(0.25)
                self.assertEqual(app.val("ssid"), "Garden")
                self.assertEqual(app.focused.id, "wifiPass")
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
            self.assertIn("a" * 64, first_boot("octopi", ("Garden", key, "US"))().script)
