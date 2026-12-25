import contextlib
import copy
import io
import json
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
        self.assertEqual(self.cli("connect", code=2)["action"], "verify")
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
