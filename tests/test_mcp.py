import contextlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from jsonschema import Draft202012Validator

    from spoolup.mcp import runtime, setup
except ImportError:
    raise unittest.SkipTest("install .[mcp,test]")


class Foundation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.r = runtime.Runtime(self.home / "state")
        self.addCleanup(self.r.close)

    def test_real_login_events_are_private(self):
        import io

        from test_trophy import Synthetic

        api = Synthetic()
        request = api.request

        def route(path, payload=None):
            if path == "/login/" or path == "/api/logout":
                return {}
            if path == "/api/login":
                return {"name": "admin", "groups": ["admins"], "session": "synthetic-private"}
            return request(path, payload)

        api.request = route
        events = []
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            patch.object(runtime, "trust", return_value=1),
            patch.object(runtime.printer, "tunnel", return_value=contextlib.nullcontext("fake")),
            patch.object(runtime.printer, "Session", return_value=api),
            patch.object(
                runtime.printer.onboarding, "dialog", return_value="synthetic-private"
            ) as prompt,
            patch.object(runtime.printer.onboarding, "first_run", return_value=False),
        ):
            for _ in range(2):
                result = self.r.call("get_printer", {"host": "demo"}, events.append)
                self.assertIsNone(result["error"])
            prompt.assert_called_once()
            self.r.logout("demo")
            prompt.side_effect = KeyboardInterrupt
            cancel = self.r.call("get_printer", {"host": "demo"})
        self.assertEqual(cancel["error"]["code"], "cancelled")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(events[-1]["event"]["action"], "unlock_octoprint")
        self.assertNotIn("synthetic-private", json.dumps([events, result, cancel]))

    def test_snapshot_timeout_preserves_live_job(self):
        from unittest.mock import MagicMock

        from spoolup import transport
        from spoolup.mcp.events import Events

        api = transport.Session("first")
        api.forward = contextlib.ExitStack()
        self.addCleanup(api.forward.close)
        events = api.events = Events()
        events.connected = True
        payload = {"origin": "local", "path": "part.gcode", "size": 42}
        events.receive("PrintStarted", payload)
        job_id = events.active["job_id"]
        conn = MagicMock()
        conn.getresponse.side_effect = TimeoutError()
        with (
            patch.object(runtime, "trust", return_value="same"),
            patch.object(runtime.printer, "new_login", return_value=contextlib.nullcontext(api)),
            patch.object(runtime.printer, "tunnel") as tunnel,
            patch.object(transport, "LocalConnection", return_value=conn),
        ):
            result = self.r.call("get_camera", {"host": "demo"})
            self.assertEqual(result["error"]["code"], "invalid_snapshot")
            with self.r.session("demo", api.access_id) as resumed:
                self.assertIs(resumed.events, events)
                self.assertEqual(resumed.events.active["job_id"], job_id)
                events.receive("PrintDone", payload)
                self.assertEqual(resumed.events.finished[job_id]["terminal"], "completed")
            tunnel.assert_not_called()

            # The listener can discover a dead forward after the HTTP timeout.
            events.connected = False
            tunnel.return_value = contextlib.nullcontext("second")
            with self.r.session("demo", api.access_id) as resumed:
                self.assertEqual(resumed.endpoint, "second")
                self.assertFalse(hasattr(resumed, "events"))
            tunnel.assert_called_once_with("demo")

    def test_truncated_revision_reopens_forward_on_next_request(self):
        from unittest.mock import MagicMock

        from spoolup import transport

        api = transport.Session("first")
        api.forward = contextlib.ExitStack()
        self.addCleanup(api.forward.close)
        conn = MagicMock()
        response = conn.getresponse.return_value
        response.status = 200
        response.length = 10
        response.read.side_effect = [b"short", b""]
        with (
            patch.object(runtime, "trust", return_value="same"),
            patch.object(runtime.printer, "new_login", return_value=contextlib.nullcontext(api)),
            patch.object(runtime.printer, "tunnel", return_value=contextlib.nullcontext("second")) as tunnel,
            patch.object(transport, "LocalConnection", return_value=conn),
        ):
            with self.assertRaisesRegex(runtime.Intervention, "disconnected"):
                with self.r.session("demo"):
                    api.revision("part.gcode")
            tunnel.assert_not_called()
            with self.r.session("demo", api.access_id) as resumed:
                self.assertEqual(resumed.endpoint, "second")
            conn.request.assert_called_once()
            tunnel.assert_called_once_with("demo")

    def test_lost_forward_keeps_login_without_repeating_dispatch(self):
        from unittest.mock import MagicMock

        from spoolup import transport

        api = transport.Session("first")
        api.cookies.load("csrf_token_P5000=synthetic")
        conn = MagicMock()
        conn.getresponse.side_effect = TimeoutError()
        with (
            patch.object(runtime, "trust", return_value="same"),
            patch.object(runtime.printer, "tunnel", side_effect=[
                contextlib.nullcontext("first"), contextlib.nullcontext("second")
            ]) as tunnel,
            patch.object(runtime.printer, "Session", return_value=api),
            patch.object(runtime.printer.onboarding, "dialog", return_value="synthetic") as prompt,
            patch.object(runtime.printer.onboarding, "first_run", return_value=False),
            patch.object(runtime.printer.agent, "emit"),
            patch.object(transport, "LocalConnection", return_value=conn),
        ):
            with patch.object(api, "request", side_effect=[
                {}, {"name": "admin", "groups": ["admins"], "session": "synthetic"}
            ]):
                with self.r.session("demo"):
                    deadline = self.r.sessions["demo"][1]
                    access = api.access_id
            with self.r.session("demo", access):
                api.events = object()
                with self.assertRaises(TimeoutError):
                    api.request("/api/job", {"command": "cancel"})
            tunnel.assert_called_once()
            self.assertFalse(hasattr(api, "events"))
            with self.assertRaisesRegex(runtime.Intervention, "access_expired"):
                with self.r.session("demo", access) as resumed:
                    self.assertIs(api, resumed)
                    self.assertEqual(resumed.endpoint, "second")
                    self.assertEqual(self.r.sessions["demo"][1], deadline)
                    self.assertEqual(resumed.cookies["csrf_token_P5000"].value, "synthetic")
                    conn.request.assert_called_once()
                    conn.getresponse.side_effect = None
                    conn.getresponse.return_value.status = 401
                    resumed.request("/api/job")
            self.assertEqual([call.args[0] for call in conn.request.call_args_list], [
                "POST", "GET", "POST"  # Dispatch, fresh read, best-effort logout.
            ])
            self.assertEqual(conn.request.call_args.args[1], "/api/logout")
            self.assertNotIn("demo", self.r.sessions)
            prompt.assert_called_once()
            self.assertEqual(tunnel.call_count, 2)

    def test_discovery(self):
        self.assertIn("get_status", self.r.tools)
        for spec in self.r.tools.values():
            for k in ("inputSchema", "outputSchema"):
                Draft202012Validator.check_schema(spec[k])

    def test_cli_routes(self):
        def dispatch(args, *_):
            self.assertTrue(args.json)
            setup.interface.event("waiting", action="local")
            setup.interface.event("complete")

        with patch.object(setup.cli, "dispatch", side_effect=dispatch) as route:
            for name, cmd in setup.COMMANDS.items():
                args = (
                    {"host": "demo"}
                    if "host" in self.r.tools[name]["inputSchema"]["properties"]
                    else {}
                )
                if name in setup.WRITES:
                    args.update(request_id=runtime.token())
                if name == "configure_printer":
                    args.update(preset="prusa-mk25s")
                args["background"] = False
                updates = []
                result = self.r.call(name, args, updates.append)
                self.assertIsNone(result["error"], (name, result))
                self.assertEqual(route.call_args.args[0].action, cmd.split()[0])
                self.assertEqual(updates[0]["event"]["action"], "local")
                Draft202012Validator(self.r.tools[name]["outputSchema"]).validate(result)

    def test_restart(self):
        args = {"host": "demo", "request_id": "same-request", "background": False}
        with patch.object(setup, "run", return_value={}) as op:
            self.r.call("provision", args)
            other = runtime.Runtime(self.r.root)
            self.addCleanup(other.close)
            self.assertEqual(other.call("provision", args)["error"]["code"], "duplicate_request")
            op.assert_called_once()

    def test_identity(self):
        class Api:
            pass

        with (
            patch.object(
                runtime.printer, "new_login", side_effect=lambda h: contextlib.nullcontext(Api())
            ) as login,
            patch.object(runtime, "trust", return_value="one") as trust,
        ):
            with self.r.session("demo") as api:
                pass
            with self.r.session("demo") as same:
                self.assertIs(api, same)
            trust.return_value = "two"
            with self.assertRaises(runtime.Intervention), self.r.session("demo"):
                pass
            login.assert_called_once()

    def test_modern_discovery(self):
        import subprocess

        from spoolup.mcp import server

        meta = {
            server.PREFIX + "protocolVersion": server.MODERN,
            server.PREFIX + "clientCapabilities": {},
            server.PREFIX + "clientInfo": {"name": "test", "version": "1"},
        }
        requests = [
            {"id": i, "jsonrpc": "2.0", "method": method, "params": dict(_meta=meta, **extra)}
            for i, (method, extra) in enumerate(
                [
                    ("server/discover", {}),
                    ("tools/list", {}),
                    ("resources/list", {}),
                    (
                        "tools/call",
                        {"name": "operation_status", "arguments": {"operation_id": "unknown-id"}},
                    ),
                    ("resources/templates/list", {}),
                    ("resources/read", {"uri": "ui://spoolup/setup"}),
                ]
            )
        ]
        p = subprocess.run(
            [Path(sys.executable).with_name("spoolup-mcp")],
            input="".join(json.dumps(r) + "\n" for r in requests),
            text=True,
            capture_output=True,
            timeout=10,
            check=True,
        )
        self.assertFalse(p.stderr)
        results = {r["id"]: r["result"] for r in map(json.loads, p.stdout.splitlines())}
        self.assertEqual(results[0]["supportedVersions"][0], server.MODERN)
        self.assertEqual(len(results[1]["tools"]), len(self.r.tools))
        self.assertEqual(len(results[2]["resources"]), 3)
        self.assertTrue(results[3]["isError"])
        self.assertNotIn("ttlMs", results[3])
        for i in (0, 1, 2, 4, 5):
            self.assertEqual(results[i]["ttlMs"], 0)
            self.assertEqual(results[i]["cacheScope"], "private")
            self.assertEqual(results[i]["_meta"][server.PREFIX + "serverInfo"], server.INFO)
        self.assertTrue(all(r["resultType"] == "complete" for r in results.values()))

    def test_private_event_transport(self):
        import threading
        import time
        from types import SimpleNamespace

        from websockets.sync.server import unix_serve

        from spoolup.mcp.events import stream

        def printer_socket(ws):
            self.assertEqual(ws.request.path, "/sockjs/websocket")
            ws.send(json.dumps({"connected": {}}))
            self.assertEqual(json.loads(ws.recv()), {"auth": "admin:synthetic"})
            ws.send(json.dumps({"history": {}}))
            self.assertIn("PrintStarted", json.loads(ws.recv())["subscribe"]["events"])
            for name in ["PrintStarted", "PrintDone"]:
                ws.send(
                    json.dumps(
                        {
                            "event": {
                                "type": name,
                                "payload": {"origin": "local", "path": "four.gcode", "size": 3},
                            }
                        }
                    )
                )
            ws.close()

        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            path = str(Path(tmp) / "events")
            with unix_serve(printer_socket, path) as sock, contextlib.ExitStack() as resources:
                thread = threading.Thread(target=sock.serve_forever, daemon=True)
                thread.start()
                events = stream(
                    SimpleNamespace(endpoint=path, resources=resources, user_session="synthetic")
                )
                for _ in range(100):
                    if events.finished:
                        break
                    time.sleep(0.01)
                self.assertEqual(events.finished[events.latest]["terminal"], "completed")

    def test_setup_download(self):
        import io

        for name in setup.LIVE:
            self.assertEqual(self.r.tools[name]["_meta"]["ui"]["resourceUri"], "ui://spoolup/setup")
        self.assertNotIn("_meta", self.r.tools["operation_status"])

        def dispatch(*args):
            setup.interface.event("progress", stage="download")
            for headers in ({}, {"Content-Length": "8"}):
                stream = io.BytesIO(b"download")
                stream.headers = headers
                sink = io.BytesIO()
                setup.portable.copy_download(stream, sink)
                self.assertEqual(sink.getvalue(), b"download")
            setup.interface.event("complete", image_verified=True)

        updates = []
        with patch.object(setup.cli, "dispatch", side_effect=dispatch):
            result = self.r.call("verify_image", {"background": False}, updates.append)
        self.assertEqual([u["download_total"] for u in updates[1:]], [None, 8])
        self.assertEqual(updates[-1]["download_bytes"], 8)
        self.assertEqual(result["setup_steps"], ["download"])
        self.assertIsNone(setup.portable.DOWNLOAD_PROGRESS.get())

    def test_configure_printer_contract(self):
        from test_printer import PrinterTests

        spec = self.r.tools["configure_printer"]["inputSchema"]
        self.assertFalse({"anyOf", "oneOf"} & spec.keys())
        self.assertIn("prusa-mk25", spec["properties"]["preset"]["enum"])
        preview = dict(host="demo", dry_run=True, background=False)
        with patch.object(setup, "run") as run:
            for fields, expected in [
                ({}, "preset"),
                (dict(profile="MK2.5"), "profile"),
                (dict(profile={"model": "MK2.5"}), "width"),
                (dict(profile=dict(runtime.printer.PRUSA, nozzle=0)), "profile.nozzle"),
                (dict(profile=runtime.printer.PRUSA, preset="prusa-mk25"), "exactly once"),
                (dict(preset="prusa-mk25", dry_run=False), "request_id"),
                (dict(model="synthetic-private"), "Unexpected fields"),
            ]:
                result = self.r.call("configure_printer", {**preview, **fields})
                self.assertIn(expected, result["error"]["guidance"])
                self.assertNotIn("synthetic-private", json.dumps(result))
            run.assert_not_called()
        fixture = PrinterTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for fields in [dict(preset="prusa-mk25"), dict(profile=runtime.printer.PRESETS["prusa-mk25"])]:
            result = self.r.call("configure_printer", dict(preview, **fields))
            self.assertEqual(result["event"]["preview"]["model"], "Original Prusa i3 MK2.5")
        fixture.login.assert_not_called()

    def test_operation_wait(self):
        import threading

        op = "synthetic-wait"
        args = dict(operation_id=op, wait_seconds=20)
        self.r.publish_status(op, dict(phase="progress", event={"stage": "writing"}))
        waiting = threading.Event()
        original = self.r.changed.wait

        def notice(timeout):
            waiting.set()
            return original(timeout)

        with patch.object(self.r.changed, "wait", side_effect=notice):
            future = self.r.pool.submit(self.r.call, "operation_status", args)
            self.assertTrue(waiting.wait(1))
            self.r.publish_status(op, dict(phase="progress", event={"stage": "writing", "percent": 30}))
            self.assertFalse(future.done())
            self.assertEqual(self.r.call("operation_status", dict(operation_id=op))["event"]["percent"], 30)
            self.r.publish_status(op, dict(phase="waiting", event={"action": "move_card_and_power_on"}))
            self.assertEqual(future.result(timeout=1)["phase"], "waiting")
        self.r.publish_status(op, dict(phase="complete"))
        self.assertEqual(self.r.call("operation_status", args)["phase"], "complete")
        bad = self.r.call("operation_status", dict(args, wait_seconds=21))
        self.assertEqual(bad["error"]["code"], "invalid_arguments")

    def test_background_does_not_replay(self):
        import threading

        ready, finish = threading.Event(), threading.Event()

        def wait(runtime, name, args, update):
            update({"event": {"status": "waiting", "action": "move_card_and_power_on"}})
            update({"event": {"status": "progress", "stage": "discovery"}})
            ready.set()
            finish.wait(2)
            return {}

        with patch.object(setup, "run", side_effect=wait) as op:
            ref = self.r.call(
                "provision", {"host": "demo", "request_id": "one-only"}
            )["operation_id"]
            self.assertTrue(ready.wait(1))
            for _ in range(3):
                status = self.r.call("operation_status", {"operation_id": ref})
                self.assertEqual(status["phase"], "progress")
                self.assertEqual(status["setup_steps"], ["move_card_and_power_on", "discovery"])
                Draft202012Validator(self.r.tools["operation_status"]["outputSchema"]).validate(status)
            self.assertEqual(
                self.r.call("provision", {"host": "demo", "request_id": "two-only", "background": False})["error"][
                    "code"
                ],
                "busy",
            )
            finish.set()
            op.assert_called_once()


class TextOnly(unittest.IsolatedAsyncioTestCase):
    async def test_client(self):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("install .[test]")
        import asyncio

        asyncio.get_running_loop().slow_callback_duration = 2

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "trophy.gcode"
            target.write_bytes(b"; synthetic\nG1 X5 Y5 Z0.2\nG1 X15 E1\n")
            code = """
import sys
from pathlib import Path
sys.path.insert(0,'tests')
from test_trophy import Synthetic
from spoolup.mcp import runtime,files,server
api=Synthetic()
runtime.trust=lambda host:1
runtime.printer.new_login=lambda host:api
files.publish=api.publish
server.Runtime=lambda:runtime.Runtime(Path(sys.argv[1])/'state')
request=api.request
def simulate(url,payload=None):
    if url=='/api/job' and api.state=='Printing':
        api.reads=getattr(api,'reads',0)+1
        if api.reads==2:api.finish()
    return request(url,payload)
api.request=simulate
server.main()
"""
            params = StdioServerParameters(command=sys.executable, args=["-c", code, directory])
            async with (
                stdio_client(params) as (reader, writer),
                ClientSession(reader, writer) as client,
            ):
                await client.initialize()
                self.assertIn("get_job", {t.name for t in (await client.list_tools()).tools})

                async def call(name, **args):
                    if name != "operation_status":
                        args["host"] = "demo"
                    result = await client.call_tool(name, args)
                    self.assertFalse(result.isError, result.content[0].text)
                    self.assertNotIn(directory, result.content[0].text)
                    return json.loads(result.content[0].text)

                preview = await call("inspect_slice", file=str(target))
                op = await call(
                    "prepare_print",
                    file=str(target),
                    revision=preview["revision"],
                    request_id="transfer",
                )
                for _ in range(100):
                    state = await call("operation_status", operation_id=op["operation_id"])
                    if state.get("verified"):
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(state["verified"])
                self.assertNotIn("start_request_id", state)
                # Chat cannot start a job using the visible transfer result.
                denied = await client.call_tool("start_print", dict(
                    host="demo", path=state["path"], revision=state["revision"],
                    access_id=state["access_id"], request_id="from-chat"))
                self.assertTrue(denied.isError)
                self.assertEqual(denied.structuredContent["error"]["code"], "review_required")
                self.assertEqual((await call("get_job"))["job"]["state"], "idle")
