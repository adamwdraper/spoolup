import contextlib
import io
import json
import unittest
from unittest.mock import MagicMock, patch

from spoolup import onboarding, transport
from spoolup.__main__ import main


class Server:
    """Minimal 2.0.3 fixture with separate first-run and account states."""

    fresh = True
    account = False
    logged_in = False
    settings = None
    extra = None
    version = "2.0.3"

    def __init__(self):
        self.writes = []

    def request(self, path, payload=None):
        if payload is not None:
            self.writes.append(path)
        if path == "/":
            if self.account and not self.logged_in:
                raise transport.Intervention("login_required", "Existing login")
            return f'var VERSION = "{self.version}"; var CONFIG_FIRST_RUN = {json.dumps(self.fresh)};'
        if path == "/api/setup/wizard":
            if not self.fresh and not self.logged_in:
                raise transport.Intervention("login_required", "Existing login")
            if payload:
                assert payload == {"handled": ["corewizard", "tracking"]}
                self.fresh = False
                return {}
            state = {
                "corewizard": {"required": self.fresh, "ignored": False, "version": 4,
                               "details": {"acl": {"required": not self.account},
                                           "onlinecheck": {"required": not self.settings},
                                           "pluginblocklist": {"required": not self.settings}}},
                "tracking": {"required": not self.settings, "ignored": False},
            }
            if self.extra:
                state[self.extra] = {"required": True, "ignored": False}
            return state
        if path == "/plugin/corewizard/acl":
            assert not self.account and payload["pass1"] == payload["pass2"]
            self.account = True
        elif path == "/api/login":
            assert self.account and payload["pass"] == "fixture-private"
            self.logged_in = True
            return {"name": "admin", "groups": ["admins"]}
        elif path == "/api/logout":
            self.logged_in = False
        elif path == "/api/settings":
            assert self.logged_in
            if payload:
                self.settings = payload
            return self.settings or {}
        elif path == "/api/currentuser":
            return {"name": "admin"}
        elif path != "/login/":
            raise AssertionError(path)


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.api = Server()
        def stub(name, **kwargs):
            ctx = patch(name, **kwargs)
            self.addCleanup(ctx.stop)
            return ctx.start()
        stub("sys.platform", new="darwin")
        stub("os.geteuid", create=True, return_value=501)
        stub("spoolup.onboarding.helper", return_value="helper")
        stub("spoolup.onboarding.Session", return_value=self.api)
        self.tunnel = stub("spoolup.onboarding.tunnel", side_effect=lambda *a, **kw: contextlib.nullcontext())
        self.dialog = stub("spoolup.onboarding.dialog", return_value="fixture-private")

    def cli(self, *argv, code=0):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            self.assertEqual(main(list(argv)), code, stream.getvalue())
        self.assertNotIn("fixture-private", stream.getvalue())
        return [json.loads(line) for line in stream.getvalue().splitlines()][-1]

    def test_inspect_never_writes_or_prompts(self):
        self.assertTrue(self.cli("inspect", "--json")["administrator_needed"])
        self.tunnel.assert_called_once_with("octopi", askpass=None)
        self.dialog.assert_not_called()
        self.assertEqual(self.api.writes, [])

    def test_first_run_and_idempotence(self):
        result = self.cli("onboard")
        self.assertTrue(result["octoprint_configured"])
        self.assertEqual(result["username"], "admin")
        self.assertEqual(result["url"], "http://octopi.local/")
        self.assertEqual(self.api.settings, {
            "server": {"onlineCheck": {"enabled": True}, "pluginBlocklist": {"enabled": True}},
            "plugins": {"tracking": {"enabled": False}}})
        self.assertFalse(self.api.logged_in)
        self.assertFalse(self.api.fresh)
        self.api.writes.clear()
        self.assertTrue(self.cli("onboard")["login_required"])
        self.assertEqual(self.api.writes, [])

    def test_resume_after_account_creation(self):
        self.api.account = True
        self.assertFalse(self.cli("inspect")["administrator_needed"])
        self.assertTrue(self.cli("onboard")["octoprint_configured"])
        self.dialog.assert_called_once_with("octopi", "resume")
        self.assertNotIn("/plugin/corewizard/acl", self.api.writes)

    def test_preserve_choices(self):
        self.api.account = True
        self.api.settings = {"server": {"onlineCheck": {"enabled": False},
                                        "pluginBlocklist": {"enabled": False}},
                             "plugins": {"tracking": {"enabled": True}}}
        initial = self.api.settings
        self.cli("onboard")
        self.assertEqual(self.api.settings, initial)

    def test_cancel(self):
        self.dialog.side_effect = KeyboardInterrupt
        self.assertEqual(self.cli("onboard", code=2)["status"], "cancelled")
        self.assertEqual(self.api.writes, [])

    def test_racing_setup(self):
        def race(*args):
            self.api.account = True
            return "fixture-private"
        self.dialog.side_effect = race
        self.cli("onboard", code=2)
        self.assertEqual(self.api.writes, [])

    def test_unknown_wizard_and_version(self):
        self.api.extra = "fixture-private"
        self.assertEqual(self.cli("onboard", code=2)["action"], "review_wizard")
        self.api.version = "3.0"
        self.assertEqual(self.cli("onboard", code=2)["action"], "unsupported_version")
        self.dialog.assert_not_called()
        self.assertEqual(self.api.writes, [])

    def test_failed_verification_stops_before_finish(self):
        with patch.object(onboarding, "verify_settings", side_effect=ValueError("fixture-private")):
            self.cli("onboard", code=2)
        self.assertTrue(self.api.fresh)
        self.assertFalse(self.api.logged_in)

    def test_named_browser_without_dialog(self):
        with patch("subprocess.run") as launch:
            for host in ("octopi", "studio"):
                result = self.cli("open", "--hostname", host)
                self.assertEqual(launch.call_args.args[0], ["/usr/bin/open", f"http://{host}.local/"])
                self.assertFalse(result["encrypted"])
                self.assertFalse(result["identity_verified"])
        self.tunnel.assert_not_called()
        self.dialog.assert_not_called()

    def test_explicit_browser_tunnel(self):
        ssh = MagicMock()
        ssh.wait.side_effect = KeyboardInterrupt
        self.tunnel.side_effect = lambda *a, **kw: contextlib.nullcontext(("127.0.0.1:54321", ssh))
        with patch("subprocess.run") as launch:
            self.assertTrue(self.cli("open", "--tunnel")["tunnel_closed"])
            self.assertEqual(launch.call_args.args[0][-1], "http://127.0.0.1:54321/")
        self.dialog.assert_not_called()

    def test_credentials_local_only(self):
        self.cli("credentials")
        self.dialog.assert_called_once_with("octopi", "show")
        self.tunnel.assert_not_called()

    def test_untrusted_ssh(self):
        self.tunnel.side_effect = transport.Intervention("verify_ssh", "Verify locally")
        self.assertEqual(self.cli("onboard", code=2)["action"], "verify_ssh")
        self.dialog.assert_not_called()


class TransportTests(unittest.TestCase):
    def test_csrf_and_redirect(self):
        conn = MagicMock()
        response = conn.getresponse.return_value
        response.status = 200
        response.length = 2
        response.getheaders.return_value = [("Set-Cookie", "csrf_token_P5000=fixture; Path=/")]
        response.read.return_value = b"{}"
        api = transport.Session("endpoint")
        with patch.object(transport, "LocalConnection", return_value=conn):
            api.request("/")
            api.request("/api/login", {"user": "admin"})
            headers = conn.request.call_args.args[3]
            self.assertEqual(headers["X-CSRF-Token"], "fixture")
            self.assertIn("csrf_token_P5000=fixture", headers["Cookie"])
            response.status = 302
            response.getheader.return_value = "http://example.invalid"
            with self.assertRaises(transport.Intervention):
                api.request("/")
            self.assertEqual(conn.request.call_count, 3)

    def test_changed_key_stops_without_exposing_diagnostics(self):
        process = MagicMock()
        process.poll.return_value = 255
        process.stderr.read.return_value = b"REMOTE HOST IDENTIFICATION HAS CHANGED! fixture-private"
        with patch("spoolup.pairing.options", return_value=[]), patch("spoolup.access.checked_profile", return_value="fixture"), \
                patch("subprocess.Popen") as launch:
            launch.return_value.__enter__.return_value = process
            with self.assertRaises(transport.Intervention) as raised:
                with transport.tunnel("octopi"):
                    self.fail("changed key was accepted")
            self.assertEqual(raised.exception.args[0], "host_key_changed")
            self.assertNotIn("fixture-private", str(raised.exception))
            self.assertIn("StrictHostKeyChecking=yes", launch.call_args.args[0])

    def test_private_pipe_separate_from_output(self):
        import os

        def native(command, **kwargs):
            fd = int(kwargs["env"]["SPOOLUP_FD"])
            self.assertIn(fd, kwargs["pass_fds"])
            os.write(fd, b"fixture-private")
            return MagicMock(returncode=0, stdout=b"unrelated")

        with patch("spoolup.onboarding.helper", return_value="fixture"), \
                patch("subprocess.run", side_effect=native):
            self.assertEqual(onboarding.dialog("octopi", "resume"), "fixture-private")
