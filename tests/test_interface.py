import io
import json
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

from spoolup import agent, health, interface, macos, portable, printer
from spoolup.__main__ import main
from spoolup.transport import Intervention


def invoke(*args, code=0):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            result = main(list(args))
        except SystemExit as exc:
            result = exc.code
    if result != code:
        raise AssertionError((result, out.getvalue(), err.getvalue()))
    return out.getvalue(), err.getvalue()


class InterfaceTests(unittest.TestCase):
    @patch("spoolup.agent.run", side_effect=AssertionError)
    @patch("spoolup.printer.run", side_effect=AssertionError)
    def test_discovery_without_execution(self, *_):
        catalog = json.loads(invoke("--help", "--json")[0])
        self.assertEqual(catalog, json.loads(invoke("help", "--json")[0]))
        tools = {t["name"]: t for t in catalog["commands"]}
        self.assertEqual(set(tools), set(interface.TOOLS))
        self.assertTrue(all(t["description"] for t in tools.values()))
        self.assertFalse(tools["printer connect"]["read_only"])
        self.assertTrue(tools["status"]["read_only"])
        self.assertLess(len(json.dumps(catalog)), 3000)
        self.assertEqual(catalog["start"], "status --json")
        self.assertNotIn("$defs", json.loads(invoke("schema")[0]))
        for name, tool in tools.items():
            args = name.split()
            self.assertNotIn("input", tool)
            detail = json.loads(invoke("help", *args, "--json")[0])["commands"][0]
            self.assertEqual(detail["name"], name)
            self.assertEqual(detail["output"], "terminal" if name == "ssh" else "event")
            schema = json.loads(invoke("schema", *args)[0])
            self.assertEqual(schema["$defs"][name.replace(" ", ".")], detail["input"])
            self.assertEqual(schema, json.loads(invoke(*args, "--schema")[0]))
        cmd = json.loads(invoke("printer", "configure", "--help", "--json")[0])
        self.assertEqual(cmd["commands"][0]["name"], "printer configure")
        self.assertIn("oneOf", cmd["commands"][0]["input"]["allOf"][0])

    def test_ssh_remote_options_pass_through(self):
        with patch("spoolup.access.connect", return_value=0) as connect:
            invoke("ssh", "octopi", "remote", "--schema", "--help", "--json")
            connect.assert_called_once_with("octopi", ["remote", "--schema", "--help", "--json"])

    def test_exclusive_formats_and_options(self):
        for args in [("--json", "--markdown"), ("--jsonl", "--json"),
                     ("--json", "--authenticated", "--check-ssh")]:
            out, err = invoke("status", *args, code=1)
            self.assertEqual(json.loads(out)["error"]["code"], "invalid_arguments")
            self.assertFalse(err)

    def test_streams(self):
        def simulate(*args):
            agent.emit("waiting", action="approve_erase")
            agent.emit("progress", stage="writing", percent=20)
            agent.emit("complete", url="http://octopi.local/")
            return 0

        with patch("spoolup.agent.run", side_effect=simulate):
            out, err = invoke("install", "--json")
            self.assertEqual(json.loads(out)["status"], "complete")
            stream, empty = invoke("install", "--jsonl")
            self.assertEqual(stream, err + out)
            self.assertFalse(empty)
            for line in stream.splitlines():
                event = json.loads(line)
                self.assertTrue(set(interface.schema()["required"]) <= event.keys())
                self.assertEqual(event["operation"], "install")
                self.assertTrue({"recommendations", "suggested_command", "summary", "links"}.isdisjoint(event))

    @patch("spoolup.agent.run", side_effect=AssertionError)
    def test_removed_format_never_starts_a_write(self, _):
        for args in (["--markdown"], ["install", "--markdown"], ["provision", "--markdown"]):
            out, _ = invoke(*args, code=1)
            self.assertEqual(json.loads(out)["code"], "invalid_arguments")

    @patch("spoolup.portable.http.client.HTTPConnection")
    def test_login_redirect_only_uses_fixed_path(self, connection):
        conn = connection.return_value
        redirect, login = Mock(status=302), Mock(status=200)
        login.read.return_value = b"<title>OctoPrint Login</title> login-form"
        redirect.getheader.return_value = "/login/?redirect=other"
        conn.getresponse.side_effect = [redirect, login, redirect]
        self.assertIn("login", portable.inspect("octopi"))
        self.assertEqual(conn.request.call_args_list, [call("GET", "/"), call("GET", "/login/")])
        redirect.getheader.return_value = "https://example.org/login/"
        self.assertIsNone(portable.inspect("octopi"))
        self.assertEqual(conn.request.call_count, 3)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        def stub(name, **kwargs):
            ctx = patch(name, **kwargs)
            self.addCleanup(ctx.stop)
            return ctx.start()

        stub("sys.platform", new="darwin")
        stub("os.geteuid", create=True, return_value=501)
        self.lookup = stub("spoolup.__main__.lookup", return_value=("OctoPrint login", None))
        self.profile = stub("spoolup.access.checked_profile", return_value=Path("fixture/config"))
        self.directory = stub("spoolup.access.directory")
        self.directory.return_value.lstat.side_effect = FileNotFoundError
        self.card = stub("spoolup.macos.card", return_value=macos.Card("disk9", "private-label", 32*10**9, 123))
        self.pending = stub("os.path.lexists", return_value=False)
        stub("pathlib.Path.is_file", return_value=True)
        self.device = dict(port="/dev/ttyACM0", usb_id=printer.PRUSA_USB, instance=("1", "2"))
        self.devices = stub("spoolup.printer.devices", return_value=[self.device])
        self.health = stub("spoolup.health.check", return_value=health.summarize(dict(
            flags=1 << 16, service="active", free=2**31, cpu=42, resets=0, disconnects=0)))
        self.tunnel = stub("spoolup.status.tunnel", return_value=nullcontext("endpoint"))
        self.inspect = stub("spoolup.onboarding.inspect_api", return_value=dict(login_required=True))
        self.api = Mock()
        self.login = stub("spoolup.printer.login", return_value=nullcontext(self.api))

    def snapshot(self, *args, code=0):
        out, _ = invoke("status", *args, "--json", code=code)
        self.assertNotIn("instance", out)
        self.assertNotIn("private-error", out)
        self.assertNotIn("private-label", out)
        self.assertNotIn("disk9", out)
        return json.loads(out)

    def test_live_unknown_and_history(self):
        result = self.snapshot()
        self.assertTrue(result["pi"]["identity_verified"])
        self.assertFalse(result["identity_verified"])
        self.assertIsNone(result["octoprint"]["first_run"])
        self.assertIsNone(result["printer"]["connection"])
        hints = result["printer"]["candidates"][0]["identification"]
        self.assertIn("MK2.5", hints["possible_models"])
        self.assertEqual(result["warnings"], [{"kind": "historical_events", "code": "undervoltage"}])
        self.assertTrue(result["octoprint"]["login_required"])
        self.devices.return_value = []
        self.assertEqual(self.snapshot()["printer"]["candidates"], [])
        self.assertEqual(self.health.call_args.args[-1], None)
        self.inspect.return_value = dict(first_run=True)
        self.assertTrue(self.snapshot()["octoprint"]["first_run"])
        self.login.assert_not_called()

    def test_no_enrollment_or_login_without_trust(self):
        self.profile.side_effect = FileNotFoundError
        self.assertIsNone(self.snapshot()["printer"]["candidates"])
        self.assertEqual(self.snapshot("--authenticated", code=2)["action"], "use_installation_mac")
        self.profile.side_effect = None
        self.pending.return_value = True
        self.assertTrue(self.snapshot()["pi"]["pairing_pending"])
        self.devices.assert_not_called()
        self.pending.return_value = False
        self.devices.side_effect = Intervention("check_ssh", "Stop")
        self.assertEqual(self.snapshot("--authenticated", code=2)["action"], "check_ssh")
        self.login.assert_not_called()
        self.tunnel.assert_not_called()

    def test_operational_without_a_unique_device_or_valid_profile_is_unknown(self):
        replies = {"/api/connection": {"current": {"state": "Operational"}},
                   "/api/printerprofiles": {"profiles": {"_default": {"id": "_default", "default": True}}}}
        self.api.request.side_effect = replies.__getitem__
        for devices in ([], [self.device, dict(self.device, port="/dev/ttyACM1")], [self.device]):
            with self.subTest(count=len(devices)):
                self.devices.return_value = devices
                result = self.snapshot("--authenticated")
                self.assertEqual(result["printer"]["connection"], "Operational")
                self.assertIsNone(result["printer"]["connection_matches"])
                self.assertEqual(result["verification"]["connection"], "unknown")
                if len(devices) == 1:
                    self.assertIs(result["printer"]["profile_verified"], False)

    def test_authenticated_gets_only_and_never_verifies_communication(self):
        profile = printer.profile_for(printer.PRUSA, printer.PRUSA_USB)
        current = dict(state="Operational", connector="serial", profile=profile["id"],
                       parameters={"port": self.device["port"]})
        replies = {"/api/connection": {"current": current},
                   "/api/printerprofiles": {"profiles": {"fixture": dict(profile, default=True)}}}
        self.api.request.side_effect = replies.__getitem__
        result = self.snapshot("--authenticated")
        self.assertTrue(result["octoprint"]["authenticated"])
        self.assertTrue(result["printer"]["connection_matches"])
        self.assertEqual(result["verification"]["connection"], "verified")
        current["parameters"]["port"] = "/dev/ttyACM1"
        mismatch = self.snapshot("--authenticated")
        self.assertIs(mismatch["printer"]["connection_matches"], False)
        self.assertEqual(mismatch["verification"]["connection"], "failed")
        self.assertFalse(result["printer"]["communication_verified"])
        self.assertEqual(result["verification"]["communication"], "untested")
        current["state"] = "Printing"
        self.assertEqual(self.snapshot("--authenticated")["printer"]["connection"], "busy_or_error")
        current["state"] = "Offline"
        offline = self.snapshot("--authenticated")
        self.assertEqual(offline["printer"]["connection"], "Offline")
        self.assertEqual(offline["verification"]["connection"], "untested")
        current["state"] = "Detecting serial connection"
        detecting = self.snapshot("--authenticated")
        self.assertEqual(detecting["printer"]["connection"], current["state"])
        self.assertEqual(detecting["verification"]["connection"], "unknown")
        current["state"] = "Offline"
        self.health.return_value["current_issues"].append("undervoltage")
        self.assertIn("undervoltage", self.snapshot("--authenticated")["health"]["current_issues"])

    @patch("spoolup.macos.write", side_effect=AssertionError)
    @patch("spoolup.macos.confirm_erase", side_effect=AssertionError)
    def test_first_contact_is_read_only(self, approve, write):
        self.lookup.return_value = (None, "Hostname unavailable")
        self.profile.side_effect = FileNotFoundError
        for error, card in (
            (None, "detected"),
            (macos.NoSDCard(), "absent"),
            (ValueError("private-error"), "unsuitable"),
            (PermissionError("private-error"), "unknown"),
        ):
            with self.subTest(card=card):
                self.card.side_effect = error
                result = self.snapshot("workshop")
                self.assertEqual(result["status"], "complete")
                self.assertIsNone(result["error"])
                self.assertEqual(result["installation"], dict(managed_profile=False, sd_card=card))
                self.assertEqual(result["hostname"], "workshop.local")
                self.assertTrue({"next_action", "guidance", "recommendations", "suggested_command"}.isdisjoint(result))
        approve.assert_not_called()
        write.assert_not_called()
        self.devices.assert_not_called()
        self.login.assert_not_called()

    def test_never_suggest_install_for_existing_or_uncertain_pi(self):
        self.lookup.return_value = (None, "Hostname unavailable")
        self.pending.return_value = True
        result = self.snapshot(code=2)
        self.assertTrue(result["installation"]["managed_profile"])
        self.assertEqual(result["action"], "retry_discovery")
        self.profile.side_effect = FileNotFoundError
        self.assertEqual(self.snapshot("--authenticated", code=2)["action"], "use_installation_mac")
        self.directory.return_value.lstat.side_effect = None
        self.assertEqual(self.snapshot(code=2)["action"], "check_managed_access")
        self.directory.return_value.lstat.side_effect = FileNotFoundError
        self.assertEqual(self.snapshot("192.168.1.3", code=2)["action"], "retry_discovery")
        self.lookup.return_value = (None, portable.UNRECOGNIZED_PAGE)
        self.assertEqual(self.snapshot(code=2)["action"], "retry_discovery")
        self.lookup.return_value = ("OctoPrint login", None)
        self.assertFalse(self.snapshot()["installation"]["managed_profile"])
        self.card.assert_not_called()

    def test_offline_and_redaction(self):
        self.lookup.return_value = (None, "private-error")
        self.assertEqual(self.snapshot(code=2)["action"], "retry_discovery")
        self.devices.side_effect = ValueError("private-error")
        self.assertEqual(self.snapshot(code=2)["action"], "check_managed_access")
