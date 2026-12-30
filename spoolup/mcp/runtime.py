"""One local owner per stdio process. No stored printer history or credentials."""

import contextlib
import fcntl
import hashlib
import http.client
import os
import secrets
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from .. import access, interface, portable, printer
from ..transport import Intervention, ResponseError
from . import setup


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def token():
    return secrets.token_hex(16)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def trust(host):
    folder = access.directory(host)
    return tuple(
        hashlib.sha256(p.read_bytes()).digest() if p.exists() else None
        for p in (
            folder / "config",
            folder / "known_hosts",
            folder / "id_ed25519.pub",
            folder / "pairing",
        )
    )


def failure(code, uncertain=False):
    return {
        "outcome": "uncertain" if uncertain else "failed",
        "error": {"code": code, "retryable": False, "human_action_required": True},
    }


def close_failed_forward(api):
    # Each HTTP request uses its own SSH channel. A stalled camera can leave
    # the event stream healthy. Recheck on entry if the listener exits later.
    if not getattr(api, "http_failed", False):
        return
    if getattr(getattr(api, "events", None), "connected", False):
        return
    api.forward.close()
    if hasattr(api, "events"):
        del api.events
    api.http_failed = False
    api.disconnected = True


class Runtime:
    def __init__(self, root=None, ttl=8 * 3600):
        self.root = root or Path.home() / ".spoolup-mcp"
        self.ttl = ttl
        self.sessions = {}
        self.browsers = {}
        self.locks = defaultdict(threading.RLock)
        self.operations = {}
        self.changed = threading.Condition()
        self.pool = ThreadPoolExecutor(4)
        self.stop = threading.Event()
        self.tools = {}
        setup.tools(self.add)
        from . import jobs

        jobs.tools(self.add)
        from . import views

        views.tools(self.add)
        self.maintenance = threading.Thread(target=self.reap, daemon=True)
        self.maintenance.start()

    def add(self, name, description, schema, read, view=None, **fields):
        output = dict(
            host=setup.TEXT,
            observed_at=setup.TEXT,
            outcome={"enum": ["completed", "partial", "not_started", "uncertain", "failed"]},
            error={"type": ["object", "null"]},
            warnings={"type": "array"},
            operation_id=setup.ID,
            phase=setup.TEXT,
            **fields,
        )
        tool = {
            "name": name,
            "description": description,
            "inputSchema": schema,
            "outputSchema": {
                "type": "object",
                "properties": output,
                "required": ["observed_at", "outcome", "error", "warnings"],
            },
            "annotations": {
                "readOnlyHint": read,
                "destructiveHint": not read,
                "idempotentHint": read,
            },
        }
        if view:
            tool["_meta"] = {"ui": {"resourceUri": "ui://spoolup/" + view}}
        self.tools[name] = tool

    def close_browser(self, host):
        with self.locks[host]:
            stack = self.browsers.pop(host, None)
            if stack:
                stack[0].close()

    def logout(self, host):
        with self.locks[host]:
            self.close_browser(host)
            entry = self.sessions.pop(host, None)
            if entry:
                entry[0].close()

    def reap(self):
        while not self.stop.wait(1):
            for host, (_, deadline) in list(self.browsers.items()):
                if deadline <= time.monotonic():
                    self.close_browser(host)
            for host in list(self.sessions):
                if self.locks[host].acquire(False):
                    try:
                        if host in self.sessions and time.monotonic() >= self.sessions[host][1]:
                            self.logout(host)
                    finally:
                        self.locks[host].release()

    def close(self):
        self.stop.set()
        with self.changed:
            self.changed.notify_all()
        self.pool.shutdown(wait=True)
        self.maintenance.join()
        for host in list(self.sessions):
            self.logout(host)
        for host in list(self.browsers):
            self.close_browser(host)

    @contextlib.contextmanager
    def session(self, host, expected=None):
        with self.locks[host]:
            identity = trust(host)
            entry = self.sessions.get(host)
            if entry and identity != entry[2]:
                self.logout(host)
                raise Intervention("host_key_changed", "Stop and verify the saved Pi identity.")
            if entry and time.monotonic() >= entry[1]:
                self.logout(host)
                entry = None
            if expected and (not entry or entry[3].access_id != expected):
                raise Intervention("access_expired")
            if not entry:
                with contextlib.ExitStack() as stack:
                    api = stack.enter_context(printer.new_login(host))
                    api.access_id = token()
                    if trust(host) != identity:
                        raise Intervention(
                            "host_key_changed", "Stop and verify the saved Pi identity."
                        )
                    api.resources = stack.pop_all()
                    self.sessions[host] = (
                        api.resources,
                        time.monotonic() + self.ttl,
                        identity,
                        api,
                    )
            api = self.sessions[host][3]
            close_failed_forward(api)
            try:
                if getattr(api, "disconnected", False):
                    # Only a subsequent call opens a new pinned forward. Keep the
                    # original cookie and deadline, never the previous run identity.
                    api.endpoint = api.forward.enter_context(printer.tunnel(host))
                    if trust(host) != identity:
                        raise Intervention(
                            "host_key_changed", "Stop and verify the saved Pi identity."
                        )
                    if time.monotonic() >= self.sessions[host][1]:
                        raise Intervention("access_expired")
                    api.disconnected = False
                yield api
            except ResponseError as exc:
                if exc.status == 401:
                    self.logout(host)
                raise Intervention(
                    {
                        401: "access_expired",
                        403: "permission_denied",
                        404: "not_found",
                        409: "conflict",
                    }.get(exc.status, "check_octoprint"),
                    "Check OctoPrint access.",
                )
            except Intervention as exc:
                if exc.args[0] in (
                    "access_expired", "check_octoprint", "check_login", "host_key_changed"
                ):
                    self.logout(host)
                raise
            except (OSError, http.client.HTTPException):
                raise Intervention("disconnected", "Check the private OctoPrint connection.")
            finally:
                close_failed_forward(api)

    @contextlib.contextmanager
    def guard(self, host, name, args):
        if name not in setup.WRITES | {"upload_file", "start_print", "control_print"} or args.get(
            "dry_run"
        ):
            yield
            return
        self.root.mkdir(mode=0o700, exist_ok=True)
        access.check_owner(self.root, folder=True)
        with contextlib.ExitStack() as stack:
            for key in [host] + (["_card"] if name in ("provision", "install_image") else []):
                lock = stack.enter_context((self.root / digest("lock:" + key)).open("a"))
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Intervention("busy")
            # Burn the request before dispatch, including across process crashes.
            path = self.root / digest("request:" + host + ":" + args["request_id"])
            try:
                with path.open("xb") as marker:
                    os.fsync(marker.fileno())
            except FileExistsError:
                raise Intervention("duplicate_request")
            fd = os.open(self.root, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            yield

    @staticmethod
    def stage(snapshot):
        event = snapshot.get("event", {})
        return snapshot.get("phase"), event.get("stage"), event.get("action")

    def publish_status(self, op, data):
        with self.changed:
            previous = self.operations.get(op, {})
            self.operations[op] = data
            if self.stage(previous) != self.stage(data):
                self.changed.notify_all()

    def operation_status(self, args, base, cancel):
        op = args["operation_id"]
        deadline = time.monotonic() + args.get("wait_seconds", 0)
        with self.changed:
            initial = self.stage(self.operations.get(op, {}))
            while True:
                current = self.operations.get(op)
                if current is None:
                    return {**base, **failure("unknown_operation", True)}
                remaining = deadline - time.monotonic()
                if (remaining <= 0 or self.stage(current) != initial or self.stop.is_set()
                        or cancel.is_set() or current["phase"] in
                        ("complete", "verified", "failed", "uncertain")):
                    return current
                self.changed.wait(min(remaining, 0.5))

    def call(self, name, args, notify=lambda data: None, cancel=None):
        cancel = cancel or threading.Event()
        base = {"observed_at": now(), "warnings": [], "error": None, "outcome": "completed"}
        if name not in self.tools:
            return {**base, **failure("invalid_arguments")}
        validator = Draft202012Validator(self.tools[name]["inputSchema"])
        invalid = next(validator.iter_errors(args), None)
        if name == "configure_printer":
            issue = setup.profile_issue(args, invalid)
            if issue:
                result = failure("invalid_arguments")
                result["error"]["guidance"] = issue + " " + setup.PROFILE_HELP
                return {**base, **result}
        elif invalid:
            return {**base, **failure("invalid_arguments")}
        if name == "operation_status":
            return self.operation_status(args, base, cancel)
        if "host" in args or name in ("get_status", "find_printer_host"):
            base["host"] = args.get("host", "octopi")
        if "host" in base:
            try:
                if name in ("get_status", "find_printer_host"):
                    portable.address(base["host"])
                else:
                    portable.hostname(base["host"])
            except ValueError:
                base.pop("host")
                return {**base, **failure("invalid_host")}
        op = token()
        live = name in setup.LIVE
        if live:
            base["setup_tool"] = name
        bg = args.get("background", live) or name == "upload_file"
        snapshot = dict(base, operation_id=op, outcome="partial", phase="queued")
        if bg:
            if len(self.operations) >= 256:
                for key, old in list(self.operations.items()):
                    if old["phase"] in ("complete", "failed", "verified", "uncertain"):
                        self.operations.pop(key, None)
                        break
                else:
                    return {**base, **failure("busy")}
            self.operations[op] = snapshot

        def update(data):
            nonlocal snapshot
            if "event" in data:
                event = data["event"]
                data = dict(data, phase=event["status"])
                if live:
                    # Preserve short handoffs between polls without retaining event payloads.
                    step = event.get("action") or event.get("stage")
                    steps = snapshot.get("setup_steps", [])
                    if step and steps[-1:] != [step]:
                        data["setup_steps"] = [*steps, step][-48:]
            elif name == "upload_file":
                snapshot = {k: v for k, v in snapshot.items() if k != "event"}
            if name == "upload_file" and data.get("phase") != snapshot.get("phase"):
                data = dict(
                    data,
                    phases=[*snapshot.get("phases", []), {"phase": data["phase"], "at": now()}],
                )
            snapshot = {**snapshot, **data, "observed_at": now()}
            if bg:
                self.publish_status(op, snapshot)
            elif not cancel.is_set():
                notify(snapshot)

        def execute():
            nonlocal snapshot
            host = base.get("host", "")
            # Even protected reads can reach the CLI's native login prompt.
            sink = interface.SINK.set(lambda event: update({"event": event}))
            try:
                if cancel.is_set() or self.stop.is_set():
                    raise Intervention("cancelled")
                with self.guard(host, name, args), interface.output(name, "mcp"):
                    from . import jobs

                    if name in jobs.TOOLS:
                        result = jobs.run(self, name, args, update, cancel)
                    elif name == "preview_print":
                        from .views import preview

                        result = preview(self, args)
                    else:
                        result = setup.run(self, name, args, update)
            except KeyboardInterrupt:
                # The native owner authentication dialog uses this for Cancel.
                result = {**failure("cancelled"), "outcome": "not_started"}
            except Intervention as exc:
                code = exc.args[0]
                result = failure(
                    code,
                    code in ("duplicate_request", "disconnected", "unknown_result", "uncertain"),
                )
            except ValueError:
                result = failure(
                    "invalid_data", name in ("start_print", "control_print", "upload_file")
                )
            except Exception:  # noqa: BLE001 - privacy boundary for native and hardware errors
                result = failure("unknown_result", True)
            finally:
                interface.SINK.reset(sink)
            final = {**base, **result, "observed_at": now()}
            if live:
                final["setup_steps"] = snapshot.get("setup_steps", [])
            if bg:
                final.update(
                    operation_id=op,
                    phase=result.get("phase", "failed" if final["error"] else "complete"),
                )
                if name == "upload_file":
                    snapshot = {k: v for k, v in snapshot.items() if k != "event"}
                    if final["outcome"] == "uncertain":
                        final["phase"] = "uncertain"
                    final = {
                        **snapshot,
                        **final,
                        "phases": [
                            *snapshot.get("phases", []),
                            {"phase": final["phase"], "at": now()},
                        ],
                    }
                self.publish_status(op, final)
            return final

        if bg:
            initial = snapshot
            self.pool.submit(execute)
            return initial
        return execute()
