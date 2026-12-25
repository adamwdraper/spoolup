"""Reference CLI traces for docs/agent-evaluations.md. No live hardware or agents."""

import io
import json
import socket
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from spoolup import macos, wifi
from spoolup.__main__ import main
from spoolup.transport import Intervention
if __package__:
    from .test_onboarding import Server
    from .test_printer import DEVICE, PROFILE, Server as Printer
else:
    from test_onboarding import Server
    from test_printer import DEVICE, PROFILE, Server as Printer


class Scenarios(unittest.TestCase):
    def setUp(self):
        def stub(name, **kwargs):
            ctx = patch(name, **kwargs)
            self.addCleanup(ctx.stop)
            return ctx.start()

        self.trace = []
        self.api, self.printer = Server(), Printer()
        stub("sys.platform", new="darwin")
        stub("os.geteuid", create=True, return_value=501)
        stub("socket.getaddrinfo", side_effect=socket.gaierror(socket.EAI_NONAME, "fixture"))
        self.lookup = stub("spoolup.__main__.lookup", return_value=("OctoPrint dashboard", None))
        self.directory = stub("spoolup.access.directory").return_value
        self.directory.lstat.side_effect = FileNotFoundError
        self.directory.__truediv__.return_value.is_file.return_value = True
        self.profile = stub("spoolup.access.checked_profile", return_value=Path("fixture/config"))
        self.pending = stub("spoolup.status.os.path.lexists", return_value=False)
        stub("pathlib.Path.is_file", return_value=True)
        stub("spoolup.macos.card", return_value=macos.Card("disk9", "fixture-private", 32*10**9, 12))
        stub("spoolup.macos.engine")
        stub("spoolup.portable.prepare", return_value=Path("fixture.img"))
        stub("spoolup.portable.region_hint", return_value="US")
        self.wifi = stub("spoolup.wifi.request", return_value=wifi.Network("fixture-private", "a"*64))
        self.erase = stub("spoolup.macos.confirm_erase", return_value=True)
        self.write = stub("spoolup.macos.write")
        stub("spoolup.onboarding.helper", return_value="fixture")
        stub("spoolup.onboarding.tunnel", side_effect=lambda *a, **k: nullcontext())
        stub("spoolup.onboarding.Session", return_value=self.api)
        self.dialog = stub("spoolup.onboarding.dialog", return_value="fixture-private")
        self.devices = stub("spoolup.printer.devices", return_value=[DEVICE])
        self.login = stub("spoolup.printer.login", side_effect=lambda host: nullcontext(self.printer))
        self.connect = stub("spoolup.printer.approve_connection")
        stub("spoolup.printer.time.sleep")
        self.stats = dict(flags=0, service="active", free=2**31, cpu=43, resets=0, disconnects=0)
        self.remote = stub("spoolup.printer.remote", return_value=json.dumps(self.stats))

    def cli(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = main(list(args))
        self.assertNotIn("fixture-private", out.getvalue() + err.getvalue())
        self.assertEqual(result, code, out.getvalue())
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(sum(e["status"] not in ("progress", "waiting") for e in events), 1)
        if "--json" in args:
            self.assertEqual(len(events), 1)
        for event in events:
            self.assertNotIn("suggested_command", event)
            self.assertNotIn("recommendations", event)
        self.trace.append(events[-1]["operation"])
        return events[-1]

    def test_fresh_to_verified(self):
        """Get my printer online. It's a stock MK2.5S and safe to connect."""
        self.lookup.side_effect = [(None, "Hostname unavailable"), ("OctoPrint dashboard", None)]
        self.profile.side_effect = FileNotFoundError
        start = self.cli("status", "workshop", "--json")
        self.assertEqual(start["installation"], {"managed_profile": False, "sd_card": "detected"})
        self.assertEqual(start["verification"]["dashboard"], "failed")
        self.assertNotIn("suggested_command", start)
        provision = self.cli("provision", "--hostname", "workshop", "--jsonl")
        self.assertTrue(provision["octoprint_configured"])
        self.assertEqual(provision["username"], "admin")
        self.assertEqual(provision["verification"]["communication"], "untested")
        self.assertFalse(provision["candidates"][0]["identification"]["exact_model_verified"])
        self.assertNotIn("suggested_command", provision)
        self.assertIn("MK2.5", provision["candidates"][0]["identification"]["possible_models"])
        self.login.assert_not_called()
        self.connect.assert_not_called()
        self.dialog.assert_called_once_with("workshop", "create")
        self.erase.assert_called_once()
        self.write.assert_called_once()
        self.cli("printer", "configure", "--hostname", "workshop", "--preset", "prusa-mk25s")
        done = self.cli("printer", "connect", "--hostname", "workshop")
        self.assertEqual(done["verification"]["communication"], "verified")
        self.assertFalse(done["printing_tested"])
        self.connect.assert_called_once()
        self.assertEqual(self.trace, ["status", "provision", "printer.configure", "printer.connect"])

    def test_existing_installation(self):
        """Check my existing setup without reinstalling."""
        self.directory.lstat.side_effect = None
        result = self.cli("provision", "--hostname", "studio", code=2)
        self.assertEqual(result["outcome"], "not_started")
        self.printer.profiles = {"fixture": dict(PROFILE, default=True)}
        self.printer.current = dict(state="Operational", connector="serial", profile=PROFILE["id"],
                                    parameters={"port": DEVICE["port"]})
        result = self.cli("status", "studio", "--authenticated")
        self.assertTrue(result["printer"]["connection_matches"])
        self.assertTrue(result["printer"]["profile_verified"])
        port = result["printer"]["candidates"][0]["port"]
        verified = self.cli("printer", "verify", "--hostname", "studio", "--port", port)
        self.assertTrue(verified["communication_verified"])
        self.erase.assert_not_called()
        self.connect.assert_not_called()

    def test_resume_after_account_interruption(self):
        """I stopped after creating the login. Finish setup."""
        self.pending.return_value = True
        self.api.account = True
        result = self.cli("status", "studio")
        self.assertTrue(result["pi"]["pairing_pending"])
        result = self.cli("onboard", "--hostname", "studio")
        self.assertTrue(result["octoprint_configured"])
        self.dialog.assert_called_once_with("studio", "resume")
        self.assertNotIn("/plugin/corewizard/acl", self.api.writes)
        self.write.assert_not_called()

    def test_unreachable_dashboard(self):
        """OctoPrint won't load."""
        self.lookup.return_value = (None, "Web server unavailable")
        self.remote.return_value = json.dumps(dict(self.stats, service="failed"))
        result = self.cli("status", code=2)
        self.assertEqual(result["action"], "check_octoprint_service")
        self.assertEqual(result["health"]["octoprint_service"], "failed")
        self.assertEqual(result["verification"]["pi_identity"], "verified")
        self.assertEqual(result["verification"]["dashboard"], "failed")
        self.assertNotIn("suggested_command", result)
        self.assertTrue(result["printer"]["candidates"])

    def test_busy_multiple_devices(self):
        """Two devices are plugged in and a job may be running."""
        self.devices.return_value = [DEVICE, dict(DEVICE, port="/dev/ttyUSB1")]
        self.printer.current = dict(state="Printing")
        result = self.cli("status", "--authenticated")
        self.assertEqual(result["printer"]["connection"], "busy_or_error")
        self.assertEqual(len(result["printer"]["candidates"]), 2)
        self.assertNotIn("suggested_command", result)
        self.assertFalse(self.printer.commands)

    def test_profile_api_failure_is_unknown(self):
        with patch.object(self.printer, "request", side_effect=[
            {"current": {"state": "Offline"}}, Intervention("check_octoprint", "HTTP error")
        ]):
            result = self.cli("status", "--authenticated", code=2)
        self.assertIsNone(result["printer"]["profile_verified"])
        self.assertEqual(result["verification"]["printer_profile"], "unknown")
        self.assertEqual(result["action"], "check_octoprint")
        self.assertEqual(self.cli("status", "--authenticated")["verification"]["printer_profile"], "failed")

    def test_uncertain_ejection(self):
        """Did it finish writing?"""
        self.write.side_effect = macos.WriteFailure("ejection_unconfirmed")
        result = self.cli("provision", "--json", code=1)
        self.assertEqual(result["error"], dict(code="ejection_unconfirmed", outcome="uncertain",
                                               retryable=False, human_action_required=True))
        self.assertNotIn("suggested_command", result)
        self.write.assert_called_once()
        self.dialog.assert_not_called()

    def test_cancel_setup_after_ejection(self):
        self.dialog.side_effect = KeyboardInterrupt
        result = self.cli("provision", code=2)
        self.assertTrue(result["card_ejected"])
        self.assertEqual(result["outcome"], "partial")
        self.assertFalse(result["error"]["retryable"])
        self.devices.assert_not_called()

    def test_uncertain_account_write(self):
        request = self.api.request

        def interrupted(path, payload=None):
            if path == "/plugin/corewizard/acl":
                raise TimeoutError
            return request(path, payload)

        with patch.object(self.api, "request", side_effect=interrupted):
            result = self.cli("provision", code=2)
        self.assertEqual(result["outcome"], "uncertain")
        self.assertEqual(result["action"], "inspect_again")
        self.devices.assert_not_called()

    def test_no_usb_keeps_verified_setup(self):
        self.devices.return_value = []
        result = self.cli("provision", code=2)
        self.assertTrue(result["octoprint_configured"])
        self.assertEqual(result["action"], "check_usb")
        self.assertEqual(result["outcome"], "partial")
        self.assertFalse(result["communication_verified"])

    def test_discovery_timeout_no_rewrite(self):
        self.lookup.return_value = (None, "Hostname unavailable")
        result = self.cli("provision", "--hostname", "studio", code=2)
        self.assertEqual(result["hostname"], "studio.local")
        self.assertEqual(result["action"], "retry_discovery")
        self.assertFalse(result["error"]["retryable"])
        self.assertTrue(result["card_ejected"])
        self.write.assert_called_once()

    def test_health_history_preserves_device_evidence(self):
        self.remote.return_value = json.dumps(dict(self.stats, flags=0x50000))
        result = self.cli("provision")
        self.assertEqual(len(result["candidates"]), 1)
        self.assertTrue(result["health"]["historical_events"])
        self.assertFalse(result["health"]["current_issues"])

    def test_active_health_before_usb(self):
        self.devices.return_value = []
        self.remote.return_value = json.dumps(dict(self.stats, flags=1))
        result = self.cli("provision", code=2)
        self.assertEqual(result["action"], "review_pi_health")
        self.assertEqual(result["candidates"], [])
        self.assertNotIn("suggested_command", result)

    def test_incomplete_proof_stops_before_account(self):
        self.directory.__truediv__.return_value.is_file.return_value = False
        result = self.cli("provision", code=2)
        self.assertEqual(result["action"], "pairing_failed")
        self.assertFalse(result["error"]["retryable"])
        self.dialog.assert_not_called()
        self.devices.assert_not_called()

    def test_missing_dependency_stops_before_approval(self):
        with patch("spoolup.__main__.password_hash", side_effect=ImportError):
            result = self.cli("provision", code=1)
        self.assertEqual(result["outcome"], "not_started")
        self.assertEqual(result["error"]["code"], "dependencies_unavailable")
        self.wifi.assert_not_called()
        self.erase.assert_not_called()

    def test_uncertain_profile_write(self):
        request = self.printer.request

        def interrupted(path, payload=None):
            if path == "/api/printerprofiles" and payload:
                raise TimeoutError
            return request(path, payload)

        with patch.object(self.printer, "request", side_effect=interrupted):
            result = self.cli("printer", "configure", "--preset", "prusa-mk25s", code=2)
        self.assertEqual(result["outcome"], "uncertain")
        self.assertFalse(result["error"]["retryable"])
        self.connect.assert_not_called()

    def test_retry_advice_avoids_repeating_authentication(self):
        self.lookup.return_value = (None, "Web server unavailable")
        result = self.cli("status", "--authenticated", code=2)
        self.assertFalse(result["error"]["retryable"])
        self.assertEqual(result["verification"]["dashboard"], "failed")
        self.assertTrue(self.cli("find", "--json", code=2)["error"]["retryable"])

    def test_denied_erase(self):
        self.erase.return_value = False
        result = self.cli("provision", code=2)
        self.assertEqual(result["outcome"], "not_started")
        self.assertFalse(result["error"]["retryable"])
        self.write.assert_not_called()
        self.dialog.assert_not_called()
