"""No hardware, network, system dialogs or real credentials."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

try:
    from PIL import Image

    from spoolup.mcp import events, files, runtime
    from spoolup.transport import Intervention
except ImportError:
    raise unittest.SkipTest("install .[mcp,test]")


class Synthetic:
    def __init__(self, model="MK2.5"):
        self.model = model
        self.state = "Operational"
        self.events = events.Events()
        self.events.connected = True
        self.storage = {}
        self.file = {}
        self.posts = []
        self.logins = 0
        self.lost = False
        self.fault = ""

    def __enter__(self):
        self.logins += 1
        return self

    def __exit__(self, *exc):
        pass

    def revision(self, path):
        return hashlib.sha256(self.storage[path]).hexdigest()

    def publish(self, host, name, source, size, revision, update):
        if name in self.storage:
            raise Intervention("file_conflict")
        self.storage[name] = source.read()
        update({"phase": "awaiting_receipt", "sent": size})

    def finish(self, kind="PrintDone"):
        self.events.receive(kind, self.file)
        self.state = "Operational"

    def request(self, url, payload=None):
        if payload:
            self.posts.append(payload)
            if payload["command"] == "analyse":
                return {}
            if payload["command"] == "select":
                path = url.split("/local/")[1]
                self.file = {"path": path, "origin": "local", "size": len(self.storage[path])}
                self.state = "Printing"
                self.events.receive("PrintStarted", self.file)
            elif payload["command"] == "cancel":
                self.finish("PrintCancelled")
            elif payload["command"] == "pause":
                self.state = "Paused" if payload["action"] == "pause" else "Printing"
            else:
                raise AssertionError
            if self.lost:
                raise OSError("private")
            return {}
        if url == "/api/connection":
            return {"current": {"state": self.state, "profile": "primary"}}
        if url == "/api/printerprofiles":
            return {
                "profiles": {
                    "primary": {
                        "id": "primary",
                        "model": self.model,
                        "volume": {
                            "width": 250 if self.model == "MK2.5" else 300,
                            "depth": 210,
                            "height": 200,
                            "origin": "lowerleft",
                        },
                        "extruder": {"count": 1, "nozzleDiameter": 0.4},
                        "heatedBed": True,
                    }
                }
            }
        if url == "/api/printer/error":
            return {"error": "MINTEMP BED private"}
        if url == "/api/settings":
            return {
                "folder": {"uploads": "/home/pi/.octoprint/uploads"},
                "webcam": {"snapshotWebcam": "one"},
                "private": "private",
            }
        if url == "/api/job":
            return {
                "job": {"file": self.file},
                "state": self.state,
                "error": self.fault,
                "progress": {
                    "completion": 100,
                    "printTime": 0,
                    "printTimeLeft": 0,
                    "printTimeLeftOrigin": "linear",
                },
            }
        if url.startswith("/api/printer?"):
            return {
                "temperature": {
                    "tool0": {"actual": 211, "target": 215},
                    "bed": {"actual": 0, "target": 60},
                    "history": [{"time": time.time()}],
                }
            }
        if url.startswith("/api/files/local/"):
            path = url.split("/local/")[1].split("?")[0]
            return {"path": path, "size": len(self.storage[path])}
        if url.startswith("/api/files/local"):
            return {
                "files": [
                    {"path": k, "size": len(v), "type": "machinecode"}
                    for k, v in self.storage.items()
                ],
                "usage": {"free": 12345},
            }
        raise AssertionError

    def snapshot(self):
        f = io.BytesIO()
        Image.new("RGB", (20, 20), "yellow").save(f, "JPEG")
        return f.getvalue()


class Trophy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.r = runtime.Runtime(self.home / "state")
        self.addCleanup(self.r.close)
        self.api = Synthetic()
        self.slice = self.home / "four.gcode"
        self.slice.write_bytes(b"; 101.6 mm PLA\nG1 Y0\n")
        for target, value in [
            (runtime, "trust"),
            (runtime.printer, "new_login"),
            (files, "publish"),
        ]:
            m = patch.object(target, value)
            f = m.start()
            self.addCleanup(m.stop)
            if value == "new_login":
                f.return_value = self.api
            if value == "trust":
                f.return_value = 1
            if value == "publish":
                f.side_effect = self.api.publish

    def call(self, name, **args):
        if name != "operation_status":
            args["host"] = "demo"
        data = self.r.call(name, args)
        self.assertNotIn("private", json.dumps(data))
        self.assertNotIn(str(self.home), json.dumps(data))
        return data

    def transfer(self):
        response = self.call("upload_file", file=str(self.slice), request_id=runtime.token())
        for i in range(300):
            x = self.call("operation_status", operation_id=response["operation_id"])
            if x["outcome"] != "partial":
                break
            time.sleep(0.005)
        self.assertTrue(x.get("verified"), x)
        self.assertEqual(x["revision"], hashlib.sha256(self.slice.read_bytes()).hexdigest())
        self.assertFalse(self.api.file)
        return {"path": x["path"], "revision": x["revision"], "request_id": x["start_request_id"]}

    def test_trophy(self):
        info = self.call("get_printer")
        self.assertEqual(info["last_fault"], "MINTEMP BED")
        self.assertIsNone(info["current_fault"])
        args = self.transfer()
        started = self.call("start_print", **args)
        self.assertTrue(started.get("observed"), started)
        ref = started["job"]["job_id"]
        self.assertEqual(self.call("start_print", **args)["error"]["code"], "duplicate_request")
        sample = self.call("monitor_print", job_id=ref)
        self.assertEqual(sample["job"]["remaining_seconds"], 0)
        self.assertEqual(sample["temperatures_c"]["bed"]["actual"], 0)
        self.assertIsNone(sample["terminal"])
        self.assertIn("_image", self.call("get_camera"))
        for action in ("pause", "resume"):
            result = self.call(
                "control_print", job_id=ref, action=action, request_id=runtime.token()
            )
            self.assertTrue(result["observed"])
        self.api.finish()
        self.assertEqual(
            self.call("monitor_print", job_id=ref)["terminal"]["terminal"], "completed"
        )
        args.update(request_id=runtime.token())
        second = self.call("start_print", **args)["job"]["job_id"]
        self.assertNotEqual(second, ref)
        self.assertEqual(
            self.call("control_print", job_id=ref, action="cancel", request_id=runtime.token())[
                "error"
            ]["code"],
            "stale_job",
        )
        self.assertTrue(
            self.call("control_print", job_id=second, action="cancel", request_id=runtime.token())[
                "observed"
            ]
        )
        self.assertEqual(
            self.call("monitor_print", job_id=second)["terminal"]["terminal"], "cancelled"
        )
        self.assertEqual(self.api.logins, 1)
        self.assertEqual(len(self.api.posts), 6)

    def test_replacement_and_loss(self):
        args = self.transfer()
        original = self.api.storage[args["path"]]
        self.api.storage[args["path"]] = b"x" * len(original)
        self.assertEqual(self.call("start_print", **args)["error"]["code"], "changed_file")
        self.api.storage[args["path"]] = original
        self.api.lost = True
        args.update(request_id=runtime.token())
        self.assertEqual(self.call("start_print", **args)["outcome"], "uncertain")
        self.call("start_print", **args)
        self.assertEqual(len(self.api.posts), 2)
        self.api.state = "Operational"
        self.assertIsNone(self.call("monitor_print", job_id=self.api.events.latest)["terminal"])

    def test_expiry(self):
        access = self.call("get_job")["access_id"]
        self.call("logout")
        self.assertEqual(self.call("get_job", access_id=access)["error"]["code"], "access_expired")
        self.assertEqual(self.api.logins, 1)

    def test_atomic_publish(self):
        folder = self.home / ".octoprint/uploads"
        folder.mkdir(parents=True)

        def race(i):
            data = bytes([i]) * 300000
            header = json.dumps(
                ["race.gcode", len(data), hashlib.sha256(data).hexdigest()]
            ).encode()
            return subprocess.run(
                [sys.executable, "-c", files.PUBLISH],
                input=header + b"\n" + data,
                env=dict(os.environ, HOME=str(self.home.resolve())),
                capture_output=True,
                check=False,
            ).returncode

        with ThreadPoolExecutor(4) as pool:
            codes = list(pool.map(race, range(4)))
        self.assertEqual(sorted(codes), [0, 4, 4, 4])
        self.assertEqual((folder / "race.gcode").read_bytes(), bytes([codes.index(0)]) * 300000)

    def test_failure_and_interrupted_observation(self):
        import threading

        args = self.transfer()
        ref = self.call("start_print", **args)["job"]["job_id"]
        stop = threading.Event()
        result = self.r.call(
            "monitor_print",
            {"host": "demo", "samples": 3, "job_id": ref},
            lambda _: stop.set(),
            stop,
        )
        self.assertEqual(len(result["samples"]), 1)
        self.assertEqual(self.api.state, "Printing")
        self.api.finish("PrintFailed")
        self.assertEqual(self.call("monitor_print", job_id=ref)["terminal"]["terminal"], "failed")

    def test_duplicate_basenames(self):
        self.api.storage = {"a/test.gcode": b"G1", "b/test.gcode": b"G2"}
        self.assertEqual(len(self.call("list_files")["files"]), 2)
        self.assertEqual(self.call("list_files", folder="b")["files"][0]["path"], "b/test.gcode")

    def replay(self, fresh, interactive, model):
        from test_agent_scenarios import DEVICE, PROFILE, Scenarios

        from spoolup.mcp import views
        from spoolup.mcp.server import tool_result

        self.api.model = model
        fixture = Scenarios()
        fixture.setUp()
        try:
            if fresh:
                fixture.lookup.side_effect = [
                    (None, "Hostname unavailable"),
                    ("OctoPrint dashboard", None),
                ]
                fixture.profile.side_effect = FileNotFoundError
                self.assertEqual(
                    self.call("get_status")["event"]["installation"]["sd_card"], "detected"
                )
                steps = []
                installed = self.r.call(
                    "provision", {"host": "demo", "request_id": runtime.token(), "background": False}, steps.append
                )
                self.assertTrue(installed["event"]["octoprint_configured"])
                self.assertIn("move_card_and_power_on", [s["event"].get("action") for s in steps])
                self.assertTrue(
                    self.call(
                        "configure_printer", preset="prusa-mk25s", request_id=runtime.token(), background=False
                    )["event"]["profile_verified"]
                )
                self.assertTrue(
                    self.call("connect_printer", request_id=runtime.token(), background=False)["event"][
                        "communication_verified"
                    ]
                )
                fixture.erase.assert_called_once()
                fixture.write.assert_called_once()
                fixture.connect.assert_called_once()
            else:
                fixture.printer.profiles = {"fixture": dict(PROFILE, default=True)}
                fixture.printer.current = {
                    "state": "Operational",
                    "connector": "serial",
                    "profile": PROFILE["id"],
                    "parameters": {"port": DEVICE["port"]},
                }
                self.assertTrue(
                    self.call("get_status", authenticated=True)["event"]["printer"][
                        "connection_matches"
                    ]
                )
                fixture.erase.assert_not_called()
                fixture.connect.assert_not_called()
        finally:
            fixture.doCleanups()
        self.assertEqual(self.api.posts, [])
        info = self.call("get_printer")
        self.assertEqual(info["profile"]["volume"]["width"], 250 if model == "MK2.5" else 300)
        self.assertEqual(info["profile"]["nozzle_mm"], 0.4)
        original = self.home / "first.gcode"
        original.write_bytes(b"; 101.6 mm Tough PLA\nG1 Y-3\n")
        estimates = [
            {
                "label": "4 inch · 101.6 mm",
                "material": "Yellow 1.75 mm Tough PLA",
                "seconds": 9840,
                "grams": 22.2,
                "layer_mm": 0.15,
                "infill_percent": 12,
                "supports": False,
            },
            {"label": "Prior ABS preset"},
        ]
        first = self.call(
            "preview_print",
            file=str(original),
            warning="Priming move below Y minimum",
            highlight=[[0, 0, 0], [1, -3, 0]],
            estimates=estimates,
        )
        self.assertEqual(first["highlight"][1][1], -3)
        model_file = self.home / "sample.stl"
        model_file.write_bytes(
            b"solid test\nvertex 0 0 0\nvertex 1 0 101.6\nvertex 0 1 0\nendsolid"
        )
        second = self.call(
            "preview_print",
            file=str(self.slice),
            model=str(model_file),
            layers=[{"number": 1, "paths": [[[0, 0, 0.15], [1, 0, 0.15]]]}],
            estimates=estimates[:1],
        )
        self.assertNotEqual(first["revision"], second["revision"])
        self.assertIn(b"Y-3", original.read_bytes())
        response = tool_result(second)
        self.assertNotIn("mesh", response["content"][0]["text"])
        if interactive:
            self.assertTrue(response["_meta"]["mesh"])
            for view in ("preview", "transfer", "monitor"):
                self.assertTrue(views.resource("ui://spoolup/" + view)["text"])
        else:
            self.assertIn("22.2", response["content"][0]["text"])
        args = self.transfer()
        self.assertEqual(second["revision"], args["revision"])
        self.api.state = "Error"
        self.api.fault = "MINTEMP BED private"
        self.assertEqual(self.call("get_job")["current_fault"], "MINTEMP BED")
        self.api.fault = ""
        self.api.state = "Operational"
        self.assertIsNone(self.call("get_printer")["current_fault"])
        result = self.call("start_print", **args)
        self.assertTrue(result["observed"])
        ref = result["tracked_job"]
        self.assertIn(
            "_meta" if interactive else "_image",
            self.call("get_camera", component_only=interactive),
        )
        self.assertTrue(self.call("monitor_print", job_id=ref)["identity_matches"])
        self.api.finish()
        delivered = set()
        for _ in range(2):
            final = self.call("monitor_print", job_id=ref)
            self.assertEqual(final["delivery"], "host_required")
            self.assertEqual(final["terminal"]["terminal"], "completed")
            delivered.add(final["terminal"]["job_id"])
        self.assertEqual(delivered, {ref})
        self.assertEqual(self.api.logins, 1)
        self.assertEqual(len(self.api.posts), 2)

    def test_fresh_text(self):
        self.replay(True, False, "MK2.5")

    def test_paired_text(self):
        self.replay(False, False, "MK2.5")

    def test_fresh_apps(self):
        self.replay(True, True, "MK2.5")

    def test_paired_apps(self):
        self.replay(False, True, "MK2.5")

    def test_second_profile(self):
        self.replay(False, True, "Other")
