import contextlib
import copy
import io
import json
import tempfile
import unittest
from unittest.mock import patch

from spoolup import printer
from spoolup.__main__ import main
from spoolup.transport import Intervention


DEVICE = dict(port="/dev/ttyACM0", usb_id="2c99:0001", instance=("1", "5"),
              manufacturer="Prusa", product="MK2")
PROFILE = printer.profile_for(printer.PRUSA, DEVICE["usb_id"])


class Server:
    def __init__(self):
        self.profiles = {"_default": {"id": "_default", "default": True}}
        self.current = {"state": "Offline"}
        self.commands = []
        self.flags = dict(operational=True, ready=True, printing=False, paused=False,
                          pausing=False, cancelling=False, finishing=False,
                          resuming=False, error=False, closedOrError=False)
        self.sample = dict(tool0=dict(actual=24.2, target=0), bed=dict(actual=23, target=0))
        self.clock = 0
        self.frozen = False
        self.script = None
        self.hello = "M110 N0"
        self.fail = False
        self.connection_poll = []

    def request(self, path, payload=None):
        if payload is not None:
            self.commands.append((path, payload))
            if path == "/api/printerprofiles":
                profile = payload["profile"]
                assert profile["id"] not in self.profiles
                self.profiles["_default"]["default"] = False
                self.profiles[profile["id"]] = copy.deepcopy(profile)
            elif path == "/api/connection":
                if self.fail:
                    raise TimeoutError
                assert payload["command"] == "connect" and payload["save"] is False
                self.current = dict(state="Operational", connector="serial", profile=payload["printerProfile"],
                                    parameters=payload["parameters"])
            else:
                raise AssertionError(path)
            return {}
        if path == "/api/connection":
            if self.connection_poll and self.commands and self.commands[-1][0] == path:
                observed = self.connection_poll.pop(0)
                if isinstance(observed, Exception):
                    raise observed
                return {"current": {"state": observed}}
            return dict(current=self.current, options={"connectors": [
                dict(connector="serial", parameters=dict(port=[DEVICE["port"]], baudrate=[115200]))]})
        if path == "/api/printerprofiles":
            return {"profiles": self.profiles}
        if path == "/api/settings":
            return dict(scripts={"gcode": {"afterPrinterConnected": self.script}},
                        plugins={"serial_connector": {"helloCommand": self.hello}})
        if path.startswith("/api/printer"):
            if not self.frozen:
                self.clock += 1
            return dict(state={"flags": self.flags}, temperature=dict(self.sample, history=[dict(self.sample, time=self.clock)]))
        if path == "/api/system/info":
            return dict(systeminfo={"printer.firmware": "Prusa-Firmware 3.14.1 fixture-private"})
        raise AssertionError(path)


class PrinterTests(unittest.TestCase):
    def setUp(self):
        self.api = Server()
        def stub(name, **kwargs):
            ctx = patch(name, **kwargs)
            self.addCleanup(ctx.stop)
            return ctx.start()
        stub("sys.platform", new="darwin")
        stub("os.geteuid", create=True, return_value=501)
        stub("spoolup.printer.time.sleep")
        self.stats = dict(flags=0, service="active", free=2**31, cpu=46.5, resets=0, disconnects=0)
        self.remote = stub("spoolup.printer.remote", return_value=json.dumps(self.stats))
        self.devices = stub("spoolup.printer.devices", return_value=[DEVICE])
        self.login = stub("spoolup.printer.login", side_effect=lambda _: contextlib.nullcontext(self.api))
        self.approve = stub("spoolup.printer.approve_connection")

    def cli(self, *args, code=0):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            result = main(["printer", *args, "--json"])
        self.assertEqual(result, code, stream.getvalue())
        self.assertNotIn("fixture-private", stream.getvalue())
        return [json.loads(line) for line in stream.getvalue().splitlines()][-1]

    def configure(self):
        return self.cli("configure", "--preset", "prusa-mk25s")

    def test_detection_and_preview(self):
        self.assertNotIn("instance", self.cli("detect")["candidates"][0])
        result = self.cli("configure", "--preset", "prusa-mk25s", "--dry-run")
        self.assertEqual(result["preview"]["volume"]["height"], 200)
        self.login.assert_not_called()

    def test_usb_hints_are_candidates_only(self):
        self.devices.return_value = [DEVICE, dict(DEVICE, port="/dev/ttyUSB2", usb_id="ffff:abcd")]
        result = self.cli("detect")
        known, unknown = result["candidates"]
        self.assertEqual(result["next_action"], "select_printer")
        self.assertIn("MK2.5", known["identification"]["possible_models"])
        self.assertIn("MK2.5S", known["identification"]["possible_models"])
        for device in (known, unknown):
            self.assertNotIn("questions", device["identification"])
            self.assertFalse(device["identification"]["exact_model_verified"])
        self.assertIsNone(unknown["identification"]["family"])
        self.assertNotIn("instance", unknown)
        self.login.assert_not_called()

    def test_stdin_matches_file_and_verifies_custom_geometry(self):
        raw = json.dumps(dict(printer.PRUSA, model="Example", nozzle=0.6, width=225, heated_bed=False))
        with tempfile.NamedTemporaryFile(mode="w") as fixture:
            fixture.write(raw)
            fixture.flush()
            file_preview = self.cli("configure", "--profile", fixture.name, "--dry-run")
        with patch("sys.stdin", io.StringIO(raw)):
            self.assertEqual(self.cli("configure", "--profile", "-", "--dry-run"), file_preview)
        self.login.assert_not_called()
        with patch("sys.stdin", io.StringIO(raw)):
            self.assertTrue(self.cli("configure", "--profile", "-")["created"])
        for result in (self.cli("connect"), self.cli("verify")):
            self.assertEqual(result["nozzle_diameter_mm"], 0.6)
            self.assertEqual(result["build_volume_mm"], dict(width=225, depth=210, height=200))
            self.assertFalse(result["heated_bed"])
            self.assertFalse(result["printing_tested"])

    def test_bad_stdin_stops_before_login(self):
        raw = json.dumps(printer.PRUSA)
        for invalid in ("", "fixture-private", raw + raw, raw + " " * 4097,
                        '{"nozzle":0.6,' + raw[1:], json.dumps(dict(printer.PRUSA, width=-1))):
            with patch("sys.stdin", io.StringIO(invalid)):
                self.assertEqual(self.cli("configure", "--profile", "-", code=2)["action"], "check_profile")
        with patch("sys.stdin") as terminal:
            terminal.isatty.return_value = True
            self.assertEqual(self.cli("configure", "--profile", "-", code=2)["action"], "check_profile")
            terminal.read.assert_not_called()
        self.login.assert_not_called()
        self.assertFalse(self.api.commands)

    def test_missing_ambiguous_wrong_usb(self):
        self.devices.return_value = []
        self.assertEqual(self.cli("detect", code=2)["action"], "check_usb")
        self.devices.return_value = [DEVICE, dict(DEVICE, port="/dev/ttyUSB1")]
        self.cli("connect", code=2)
        self.devices.return_value = [dict(DEVICE, usb_id="ffff:ffff")]
        self.cli("configure", "--preset", "prusa-mk25s", code=2)
        self.login.assert_not_called()

    def test_custom_profile_validation(self):
        for bad in (dict(width=True), dict(height=0), dict(nozzle=float("nan")),
                    dict(custom_box=True), dict(model="bad\nname"), dict(heated_bed=1)):
            with self.assertRaises(Intervention):
                printer.profile_for(dict(printer.PRUSA, **bad), DEVICE["usb_id"])
        profile = printer.profile_for(dict(printer.PRUSA, model="Example", heated_bed=False), "1234:abcd")
        self.assertFalse(profile["heatedBed"])

    def test_full_flow_and_idempotence(self):
        self.assertTrue(self.configure()["created"])
        self.assertFalse(self.configure()["created"])
        self.assertIn("_default", self.api.profiles)
        self.assertEqual(self.cli("verify", code=2)["action"], "connect")
        self.assertEqual(self.cli("connect")["temperatures_c"]["bed"], 23)
        self.assertTrue(self.cli("connect")["communication_verified"])
        self.assertEqual(self.cli("verify")["firmware"]["version"], "3.14.1")
        self.assertEqual(len(self.api.commands), 2)
        self.assertEqual(self.api.commands[-1][1]["parameters"], dict(port=DEVICE["port"], baudrate=115200))
        self.approve.assert_called_once()

    def test_cancel_and_swap(self):
        self.configure()
        self.approve.side_effect = KeyboardInterrupt
        self.assertEqual(self.cli("connect", code=2)["status"], "cancelled")
        self.approve.side_effect = None
        self.devices.side_effect = [[DEVICE], [dict(DEVICE, instance=("1", "6"))]]
        self.assertEqual(self.cli("connect", code=2)["action"], "device_changed")
        self.assertEqual(len(self.api.commands), 1)

    def test_block_custom_scripts_and_existing_jobs(self):
        self.configure()
        self.api.script = "fixture-private"
        self.cli("connect", code=2)
        self.api.script = None
        self.api.hello = "fixture-private"
        self.cli("connect", code=2)
        self.api.hello = "M110 N0"
        self.api.current["state"] = "Printing"
        self.cli("connect", code=2)
        self.approve.assert_not_called()
        self.assertEqual(len(self.api.commands), 1)

    def test_recheck_after_approval(self):
        self.configure()
        self.approve.side_effect = lambda *_: self.api.current.update(state="Connecting")
        self.cli("connect", code=2)
        self.assertEqual(len(self.api.commands), 1)

    def test_unknown_outcome_no_retry(self):
        self.configure()
        self.api.fail = True
        result = self.cli("connect", code=2)
        self.assertEqual(result["action"], "verify")
        self.assertEqual(result["outcome"], "uncertain")
        self.assertFalse(result["error"]["retryable"])
        self.assertEqual(result["verification"]["connection"], "unknown")
        self.assertNotIn("suggested_command", result)
        self.assertEqual(len(self.api.commands), 2)

    def test_failed_readiness(self):
        self.configure()
        self.cli("connect")
        self.api.flags["paused"] = True
        self.cli("verify", code=2)
        self.api.flags["paused"] = False
        self.api.frozen = True
        self.cli("verify", code=2)
        self.api.frozen = False
        self.api.sample["bed"]["target"] = 60
        self.cli("verify", code=2)
        self.api.sample.pop("bed")
        self.cli("verify", code=2)
        self.api.current["profile"] = "_default"
        self.assertEqual(self.cli("verify", code=2)["action"], "connection_mismatch")
        self.assertEqual(len(self.api.commands), 2)

    def test_custom_default_preserved(self):
        self.api.profiles = {"other": {"id": "other", "default": True}}
        self.assertEqual(self.cli("configure", "--preset", "prusa-mk25s", code=2)["action"], "review_default")
        self.assertEqual(self.api.commands, [])

    def test_offline_is_expected_before_connecting(self):
        result = self.configure()
        self.assertTrue(result["profile_verified"])
        self.assertEqual(result["connection_state"], "Offline")
        self.assertEqual(result["verification"]["connection"], "untested")
        self.assertEqual(result["verification"]["communication"], "untested")
        result = self.cli("verify", code=2)
        self.assertEqual(result["connection_state"], "Offline")
        self.assertEqual(result["verification"]["communication"], "untested")
        self.assertEqual(result["action"], "connect")
        self.assertEqual(len(self.api.commands), 1)

    def test_serial_detection_polling_without_reconnection(self):
        self.configure()
        self.login.reset_mock()
        self.api.connection_poll = ["Offline", "Detecting", "Detecting serial connection",
                                    "Detecting serial connection", "Connecting"]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["printer", "connect", "--jsonl"]), 0)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([e["connection_state"] for e in events if "connection_state" in e],
                         ["Offline", "Detecting", "Detecting serial connection", "Connecting", "Operational"])
        self.assertTrue(events[-1]["communication_verified"])
        self.assertEqual(len(self.api.commands), 2)
        self.approve.assert_called_once()
        self.login.assert_called_once_with("octopi")

    def test_poll_error_and_busy_states_stop_safely(self):
        self.configure()
        for state in ("Error", "Offline after error", "Printing", "fixture-private"):
            with self.subTest(state=state):
                self.api.current = {"state": "Offline"}
                self.api.commands.clear()
                self.api.connection_poll = [state]
                before = len(self.api.commands)
                result = self.cli("connect", code=2)
                self.assertEqual(len(self.api.commands), before + 1)
                self.assertFalse(result["error"]["retryable"])
                self.assertEqual(result["verification"]["communication"], "untested")
                if state in ("Error", "Offline after error"):
                    self.assertEqual(result["connection_state"], state)
                    self.assertEqual(result["verification"]["connection"], "failed")
                    self.assertEqual(result["outcome"], "failed")
                else:
                    self.assertEqual(result["connection_state"], "busy_or_error")
                    self.assertEqual(result["outcome"], "uncertain")

    def test_poll_read_failure_retains_last_observation(self):
        self.configure()
        self.api.connection_poll = ["Detecting serial connection", TimeoutError("fixture-private")]
        result = self.cli("connect", code=2)
        self.assertEqual(result["connection_state"], "Detecting serial connection")
        self.assertEqual(result["outcome"], "uncertain")
        self.assertEqual(result["action"], "verify")
        self.assertEqual(len(self.api.commands), 2)

    def test_pending_offline_timeout_is_uncertain(self):
        self.configure()
        self.api.connection_poll = ["Offline"]
        with patch("spoolup.printer.time.monotonic", side_effect=[0, 0, 1, 61]):
            result = self.cli("connect", code=2)
        self.assertEqual(result["connection_state"], "Offline")
        self.assertEqual(result["verification"]["connection"], "unknown")
        self.assertEqual(result["outcome"], "uncertain")
        self.assertFalse(result["error"]["retryable"])
        self.assertEqual(len(self.api.commands), 2)

    def test_connection_timeout(self):
        self.configure()
        with patch("spoolup.printer.time.monotonic", side_effect=[0, 61]):
            self.assertEqual(self.cli("connect", code=2)["action"], "verify")
        self.assertEqual(len(self.api.commands), 2)

    def test_unavailable_firmware(self):
        with patch.object(self.api, "request", return_value={"systeminfo": {}}):
            self.assertIsNone(printer.firmware(self.api))

    def test_past_events_do_not_block(self):
        self.configure()
        self.remote.return_value = json.dumps(dict(self.stats, flags=0x50000, disconnects=1))
        health = self.cli("connect")["health"]
        self.assertEqual(health["current_issues"], [])
        self.assertEqual(health["historical_events"], ["undervoltage", "throttled", "usb_port_events"])
        self.assertEqual(health["usb_events_during_check"], 0)

    def test_active_faults_reported_separately(self):
        self.configure()
        self.cli("connect")
        self.remote.side_effect = [json.dumps(self.stats),
                                   json.dumps(dict(self.stats, flags=0x50005, cpu=80, free=0, resets=1))]
        result = self.cli("verify", code=2)
        self.assertTrue(result["communication_verified"])
        self.assertEqual(result["action"], "review_pi_health")
        self.assertEqual(result["health"]["current_issues"],
                         ["undervoltage", "throttled", "high_cpu_temperature", "low_disk_space", "usb_unstable"])
        self.assertEqual(result["health"]["usb_events_during_check"], 1)

    def test_health_only_no_login(self):
        self.remote.return_value = json.dumps(dict(self.stats, flags=0x50000))
        result = self.cli("verify", "--health-only")
        self.assertFalse(result["communication_verified"])
        self.assertFalse(result["health"]["current_issues"])
        self.remote.return_value = json.dumps(dict(self.stats, flags=1))
        self.cli("verify", "--health-only", code=2)
        self.login.assert_not_called()

    def test_stopped_service_before_auth(self):
        self.remote.return_value = json.dumps(dict(self.stats, service="failed"))
        result = self.cli("verify", code=2)
        self.assertEqual(result["action"], "check_octoprint_service")
        self.assertEqual(result["health"]["octoprint_service"], "failed")
        self.login.assert_not_called()

    def test_unknown_health_is_not_clean(self):
        self.configure()
        self.cli("connect")
        self.remote.return_value = "fixture-private"
        health = self.cli("verify")["health"]
        self.assertEqual(len(health["unavailable"]), 5)
        self.assertIsNone(health["usb_events_during_check"])

    def test_capping_and_temperature_flags(self):
        health = printer.health.summarize(dict(self.stats, flags=0x20008, free=2**30))
        self.assertEqual(health["historical_events"], ["frequency_capped"])
        self.assertEqual(health["current_issues"], ["soft_temperature_limit"])

    def test_profile_changed(self):
        self.configure()
        self.api.profiles[PROFILE["id"]]["volume"]["width"] = 999
        self.assertEqual(self.cli("connect", code=2)["action"], "profile_mismatch")
        self.approve.assert_not_called()

    def test_authentication_failure_is_private(self):
        self.login.side_effect = ValueError("fixture-private")
        self.cli("verify", code=2)
