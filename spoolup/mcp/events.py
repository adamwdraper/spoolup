"""Run identity comes from a continuous, authenticated OctoPrint event stream."""

import json
import threading

from websockets.exceptions import WebSocketException
from websockets.sync.client import unix_connect

from ..transport import Intervention
from .runtime import now, token

END = {"PrintDone": "completed", "PrintCancelled": "cancelled", "PrintFailed": "failed"}


class Events:
    def __init__(self):
        self.lock = threading.RLock()
        self.active = None
        self.finished = {}
        self.connected = False
        self.latest = None

    def receive(self, kind, payload):
        with self.lock:
            if not self.connected:
                return
            path = payload.get("path")
            if kind == "PrintStarted":
                self.active = None
                if payload.get("origin") == "local" and path:
                    from .readings import remote_path

                    remote_path(path)
                    self.active = {
                        "job_id": token(),
                        "path": path,
                        "size": payload.get("size"),
                        "started": now(),
                    }
                    self.latest = self.active["job_id"]
                return
            if kind not in END or not self.active:
                return
            # OctoPrint emits a delayed PrintFailed after PrintCancelled.
            if kind == "PrintFailed" and payload.get("reason") == "cancelled":
                return
            run = self.active
            self.active = None
            if (
                payload.get("origin") != "local"
                or run["path"] != path
                or payload.get("size") != run["size"]
            ):
                return
            self.finished[run["job_id"]] = dict(run, terminal=END[kind], evidence=kind, ended=now())
            if len(self.finished) > 32:
                self.finished.pop(next(iter(self.finished)))

    def attach(self, api):
        ws = unix_connect(
            api.endpoint,
            uri="ws://127.0.0.1:5000/sockjs/websocket",
            open_timeout=5,
            close_timeout=1,
            max_size=4000000,
            proxy=None,
        )
        getattr(api, "forward", api.resources).callback(ws.close)
        self.socket = ws
        if "connected" not in json.loads(ws.recv(timeout=5)):
            raise Intervention("events_unavailable")
        types = ["PrintStarted", *END]
        ws.send(json.dumps({"auth": "admin:" + api.user_session}))
        for _ in range(20):
            msg = json.loads(ws.recv(timeout=5))
            if "reauthRequired" in msg:
                raise Intervention("access_expired")
            if "history" in msg:
                break
        else:
            raise Intervention("events_unavailable")
        ws.send(json.dumps({"subscribe": {"events": types}}))
        self.connected = True

        def listen():
            try:
                for frame in ws:
                    msg = json.loads(frame)
                    if "reauthRequired" in msg:
                        break
                    if "event" in msg:
                        item = msg["event"]
                        self.receive(item["type"], item["payload"])
            except (WebSocketException, ValueError, TypeError, KeyError, AttributeError, OSError):
                # Never forward untrusted frames, session identifiers or transport errors.
                return
            finally:
                with self.lock:
                    self.connected = False
                    self.active = None
                ws.close()

        threading.Thread(target=listen, daemon=True).start()


def stream(api):
    if not hasattr(api, "events"):
        api.events = Events()
        try:
            api.events.attach(api)
        except (Intervention, WebSocketException, ValueError, TypeError, OSError):
            api.events.connected = False
            if hasattr(api.events, "socket"):
                api.events.socket.close()
    return api.events
