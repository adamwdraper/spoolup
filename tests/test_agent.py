import io
import json
import socket
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from spoolup import access, macos, wifi
from spoolup.__main__ import main


class AgentTests(unittest.TestCase):
    def setUp(self):
        def stub(target, **kwargs):
            context = patch(target, **kwargs)
            self.addCleanup(context.stop)
            return context.start()

        stub("sys.platform", new="darwin")
        stub("os.geteuid", create=True, return_value=501)
        stub("builtins.input", side_effect=AssertionError("unexpected stdin"))
        self.target = macos.Card("disk8", "private-label", 128000000000, 123)
        self.card = stub("spoolup.macos.card", return_value=self.target)
        self.engine = stub("spoolup.macos.engine")
        self.image = stub("spoolup.portable.prepare", return_value=Path("test.img"))
        self.resolve = stub("socket.getaddrinfo", side_effect=socket.gaierror(socket.EAI_NONAME, "fixture"))
        self.region = stub("spoolup.portable.region_hint", return_value="US")
        self.network = stub("spoolup.wifi.request", return_value=wifi.Network("private-network", "a"*64))
        self.approve = stub("spoolup.macos.confirm_erase", return_value=True)
        self.provision = stub("spoolup.access.provision")
        self.write = stub("spoolup.macos.write")
        self.inspect = stub("spoolup.portable.inspect", return_value="OctoPrint dashboard")

    def cli(self, *argv, expected=0):
        stream = io.StringIO()
        with redirect_stdout(stream):
            result = main(list(argv))
        output = stream.getvalue()
        self.assertEqual(result, expected, output)
        for private in ("private-label", "private-network", "a"*64, "private-path"):
            self.assertNotIn(private, output)
        return [json.loads(line) for line in output.splitlines()]

    def install(self, *args, expected=0):
        return self.cli("install", "--agent", "--wait", "0", *args, expected=expected)

    def test_agent_is_default_with_or_without_terminal(self):
        for tty in (True, False):
            for command in ([], ["install"], ["install", "--agent"], ["--json"]):
                with self.subTest(tty=tty, command=command), patch(
                    "sys.stdin.isatty", return_value=tty
                ):
                    with redirect_stdout(io.StringIO()) as stream:
                        stream.isatty = lambda: tty
                        self.assertEqual(main(command), 0)
                    events = [json.loads(line) for line in stream.getvalue().splitlines()]
                    self.assertIn("authorize_wifi", [item.get("action") for item in events])
                    self.assertEqual(events[-1]["status"], "complete")
        self.assertEqual(self.write.call_count, 8)

    def test_default_install_options(self):
        events = self.cli("--network", "ethernet", "--hostname", "studio", "--wait", "0")
        self.network.assert_not_called()
        self.assertEqual(events[-1]["url"], "http://studio.local/")
        self.assertEqual(events[-1]["next_action"], "onboard")
        self.assertEqual(events[-1]["hostname"], "studio.local")

    def test_missing_hash_backend_fails_before_setup(self):
        out, err = io.StringIO(), io.StringIO()
        with patch("spoolup.__main__.password_hash", side_effect=ImportError("private-path")), patch(
            "launch.bootstrap", side_effect=OSError("private-path")
        ) as bootstrap, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(["install", "--json"], bootstrap=bootstrap), 1)
        self.assertNotIn("private-path", out.getvalue() + err.getvalue())
        self.assertEqual(json.loads(out.getvalue())["code"], "dependencies_unavailable")
        self.assertEqual(json.loads(err.getvalue())["stage"], "dependencies")
        bootstrap.assert_called_once_with(False)
        for operation in (self.card, self.image, self.network, self.approve, self.provision, self.write):
            operation.assert_not_called()

    def test_interrupted_dependency_setup_stops_before_card(self):
        with patch("spoolup.__main__.prepare_dependencies", side_effect=KeyboardInterrupt):
            self.assertEqual(self.install(expected=130)[-1]["stage"], "dependencies")
        self.card.assert_not_called()

    def test_read_only_modes_do_not_bootstrap(self):
        with patch("spoolup.__main__.prepare_dependencies", side_effect=AssertionError):
            self.cli("find", "--json")
            self.cli("status", "192.168.1.5", "--json")
            self.cli("help", "--json")
            self.cli("schema")
            self.cli("verify", "--json")

    def test_output_flags_select_default_install_in_either_order(self):
        for args in (["--jsonl", "--network", "ethernet"], ["--network", "ethernet", "--jsonl"]):
            result = self.cli(*args)[-1]
            self.assertEqual(result["operation"], "install")
            self.assertEqual(result["next_action"], "onboard")
        self.assertEqual(self.write.call_count, 2)
        self.network.assert_not_called()

    def test_wifi_default_and_progress(self):
        def write(image, target, script, approval, report):
            self.approve.assert_called_once_with(self.target, "octopi", "Wi-Fi (US)")
            self.assertIs(approval, target)
            self.assertTrue(callable(script))
            report("Writing", 30)
            report("Verifying", 100)

        self.write.side_effect = write
        events = self.install()
        self.assertEqual([e["action"] for e in events if "action" in e],
                         ["authorize_wifi", "approve_erase", "authorize_disk", "move_card_and_power_on"])
        self.assertEqual([e["percent"] for e in events if "percent" in e], [30, 100])
        self.assertEqual(events[-1]["url"], "http://octopi.local/")
        self.assertFalse(events[-1]["identity_verified"])
        self.network.assert_called_once()

    def test_write_progress_is_bounded_per_stage(self):
        def write(*args, report):
            for stage in ("Writing", "Verifying"):
                for pct in range(101):
                    report(stage, pct)
                    report(stage, pct)
        self.write.side_effect = write
        events = self.install()
        samples = [(e["stage"], e["percent"]) for e in events if "percent" in e]
        self.assertEqual(samples, [(stage, pct) for stage in ("writing", "verifying")
                                   for pct in range(0, 101, 10)])
        self.assertEqual([e["action"] for e in events if "action" in e][-1], "move_card_and_power_on")
        self.assertEqual(events[-1]["status"], "complete")

    def test_sparse_progress_keeps_actual_readings_and_errors(self):
        def write(*args, report):
            for pct in (3, 8, 12, 9, 65, 66, 100):
                report("Writing", pct)
            report("Verifying", 8)
            raise macos.WriteFailure("verification_failed")
        self.write.side_effect = write
        events = self.install(expected=1)
        self.assertEqual([e["percent"] for e in events if "percent" in e], [3, 12, 65, 100, 8])
        self.assertEqual(events[-1]["error"]["code"], "verification_failed")
        self.write.assert_called_once()

    def test_no_card_stops_before_image(self):
        self.card.side_effect = macos.NoSDCard()
        self.assertEqual(self.install("--card-wait", "0", expected=2)[-1]["action"], "insert_sd_card")
        self.image.assert_not_called()
        self.network.assert_not_called()

    def test_insert_and_ethernet(self):
        self.card.side_effect = [macos.NoSDCard(), self.target, self.target, self.target]
        with patch("time.sleep"):
            events = self.install("--network", "ethernet", "--hostname", "workshop")
        self.assertEqual(events[0]["action"], "insert_sd_card")
        self.network.assert_not_called()
        self.region.assert_not_called()
        self.approve.assert_called_once_with(self.target, "workshop", "Ethernet")
        self.assertEqual(events[-1]["url"], "http://workshop.local/")

    def test_import_failure_no_ethernet_fallback(self):
        self.network.return_value = wifi.Network("private-network")
        self.assertEqual(self.install(expected=2)[-1]["action"], "wifi_import_unavailable")
        self.approve.assert_not_called()
        self.write.assert_not_called()

    def test_card_changed_during_import(self):
        other = macos.Card("disk8", self.target.label, self.target.size, 456)
        self.card.side_effect = [self.target, self.target, other]
        self.assertEqual(self.install(expected=2)[-1]["action"], "review_changed_card")
        self.approve.assert_not_called()
        self.write.assert_not_called()

    def test_cancel_no_keys_or_write(self):
        self.approve.return_value = False
        self.assertEqual(self.install(expected=2)[-1]["status"], "cancelled")
        self.write.assert_not_called()
        self.provision.assert_not_called()

    def test_safe_writer_diagnostics(self):
        for code, status in [("prepare_first_boot", None), ("authorization_failed", 1),
                             ("completion_missing", 0), ("ejection_unconfirmed", None)]:
            self.write.side_effect = macos.WriteFailure(code, status)
            event = self.install(expected=1)[-1]
            self.assertEqual(event["code"], code)
            self.assertEqual(event.get("imager_exit_status"), status)
            self.assertEqual(event["guidance"], macos.WRITE_MESSAGES[code])
            self.write.assert_called_once()
            self.write.reset_mock()

    def test_write_uncertain_no_retry(self):
        self.write.side_effect = ValueError("private-path")
        self.assertEqual(self.install(expected=1)[-1]["code"], "write_or_ejection_unconfirmed")
        self.write.assert_called_once()
        self.inspect.assert_not_called()

    def test_discovery_timeout_no_rewrite(self):
        self.inspect.return_value = None
        event = self.install(expected=2)[-1]
        self.assertEqual(event["action"], "retry_discovery")
        self.assertTrue(event["card_ejected"])
        self.write.assert_called_once()

    def test_collision_and_dns_error(self):
        self.resolve.side_effect = None
        self.assertEqual(self.install(expected=2)[-1]["action"], "choose_hostname")
        self.resolve.side_effect = socket.gaierror(socket.EAI_AGAIN, "temporary")
        self.assertEqual(self.install(expected=1)[-1]["stage"], "hostname")
        self.network.assert_not_called()
        self.write.assert_not_called()

    def test_read_only_json(self):
        self.assertTrue(self.cli("check", "--json")[0]["imager_verified"])
        self.assertTrue(self.cli("verify", "--json")[0]["image_verified"])
        for cmd in ("find", "status"):
            self.assertEqual(self.cli(cmd, "192.168.1.4", "--json")[-1]["url"], "http://192.168.1.4/")
        self.assertEqual(self.cli("find", "8.8.8.8", "--json", expected=1)[-1]["status"], "error")
        self.write.assert_not_called()

    def test_failed_image_redacts_error(self):
        self.image.side_effect = ValueError("private-path")
        self.assertEqual(self.install(expected=1)[-1]["stage"], "image")
        self.network.assert_not_called()
        self.approve.assert_not_called()

    def test_strict_ssh_only_on_request(self):
        with patch.object(access, "checked_profile", return_value=Path("fixture")), patch(
            "subprocess.run"
        ) as run:
            self.cli("status", "--json")
            run.assert_not_called()
            run.return_value.returncode = 0
            result = self.cli("status", "--json", "--check-ssh")
            self.assertTrue(result[0]["ssh_verified"])
            self.assertFalse(result[0]["identity_verified"])
            command = run.call_args.args[0]
            self.assertIn("StrictHostKeyChecking=yes", command)
            self.assertIn("BatchMode=yes", command)
            self.assertEqual(command[-2:], ["octopi", "true"])
            run.return_value.returncode = 255
            result = self.cli("status", "--json", "--check-ssh", expected=2)
            self.assertEqual(result[0]["action"], "check_ssh_trust_or_connection")
            self.assertEqual(run.call_count, 2)

    def test_unknown_first_option_is_redacted(self):
        for argv in (["--password", "fixture-secret"], ["--password=fixture-secret"]):
            out, err = io.StringIO(), io.StringIO()
            with self.assertRaises(SystemExit) as stopped, redirect_stdout(out), redirect_stderr(err):
                main(argv)
            self.assertEqual(stopped.exception.code, 1)
            self.assertEqual(err.getvalue(), "")
            self.assertNotIn("fixture-secret", out.getvalue())
            event = json.loads(out.getvalue())
            self.assertEqual(event["error"]["code"], "invalid_arguments")
            self.assertEqual({key: event[key] for key in ("status", "stage", "code")}, {
                "status": "error", "stage": "arguments", "code": "invalid_arguments",
            })
        self.card.assert_not_called()

    def test_arguments_no_approval_bypass(self):
        for args in (["--yes"], ["--wait", "-1"], ["--network", "private-network"]):
            with self.assertRaises(SystemExit) as exit_code, redirect_stdout(io.StringIO()) as output:
                main(["install", "--agent", *args])
            self.assertEqual(exit_code.exception.code, 1)
            self.assertEqual(json.loads(output.getvalue())["code"], "invalid_arguments")
            self.assertNotIn("private-network", output.getvalue())
        self.card.assert_not_called()

    def test_no_privileged_install(self):
        with patch("os.geteuid", return_value=0):
            self.assertEqual(self.install(expected=1)[-1]["code"], "run_as_user")
        self.card.assert_not_called()

    def test_no_implicit_country(self):
        self.region.return_value = ""
        self.assertEqual(self.install(expected=2)[-1]["action"], "specify_country")
        self.network.assert_not_called()
        self.install("--country", "ca")
        self.approve.assert_called_once_with(self.target, "octopi", "Wi-Fi (CA)")

    def test_no_write_after_interruption(self):
        self.approve.side_effect = KeyboardInterrupt
        self.assertEqual(self.install(expected=130)[-1]["status"], "interrupted")
        self.write.assert_not_called()

    def test_unsupported_platform(self):
        with patch("sys.platform", "linux"):
            self.assertEqual(self.install(expected=1)[-1]["code"], "macos_required")
        self.card.assert_not_called()


class ApprovalTests(unittest.TestCase):
    @patch("spoolup.macos.subprocess.run")
    def test_only_explicit_local_approval(self, run):
        card = macos.Card("disk8", 'test "label"', 128000000000, 123)
        for code, output, approved in [(1, "", False), (0, "", False), (0, "Erase & Install\n", True)]:
            run.return_value = subprocess.CompletedProcess([], code, output, "cancelled (-128)")
            self.assertEqual(macos.confirm_erase(card, "octopi", "Ethernet"), approved)
            argv = run.call_args.args[0]
            self.assertIn('default button "Cancel"', argv[2])
            self.assertIn(str(card), argv[3])
            self.assertNotIn(card.label, argv[2])
            self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
