"""Publish only in stock managed OctoPi storage. All file reads go through OctoPrint."""

import hashlib
import json
import shlex
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

from .. import access, pairing
from ..transport import Intervention
from .readings import number, prepare_upload, remote_path
from .runtime import token

# Constant one-shot stdin protocol. No remote code, directory or command from tools.
PUBLISH = r"""
import hashlib,json,os,re,sys,tempfile
from pathlib import Path
stream=sys.stdin.buffer
name,size,expected=json.loads(stream.readline(1024))
if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,170}[.]gcode',name):
    sys.exit(2)
folder=Path.home()/'.octoprint/uploads'
if folder.resolve(strict=True)!=folder or not folder.is_dir():
    sys.exit(2)
with tempfile.NamedTemporaryFile(dir=folder,prefix='.spoolup-') as out:
    h=hashlib.sha256()
    for data in iter(lambda:stream.read(131072),b''):
        out.write(data)
        h.update(data)
    out.flush()
    os.fsync(out.fileno())
    if out.tell()!=size or h.hexdigest()!=expected:
        sys.exit(3)
    try:
        os.link(out.name, folder/name)
    except FileExistsError:
        sys.exit(4)
    print('received',flush=True)
"""


def publish(host, name, source, size, revision, progress):
    command = [
        "/usr/bin/ssh",
        "-F",
        str(access.checked_profile(host)),
        *pairing.options(host),
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentityAgent=none",
        "-o",
        "UpdateHostKeys=no",
        "-o",
        "ConnectTimeout=8",
        "-o",
        "ServerAliveInterval=10",
        "-o",
        "ServerAliveCountMax=3",
        "-T",
        host,
        "python3 -c " + shlex.quote(PUBLISH),
    ]
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
        try:
            proc.stdin.write((json.dumps([name, size, revision]) + "\n").encode())
            start = last = time.monotonic()
            while chunk := source.read(131072):
                proc.stdin.write(chunk)
                sent = source.tell()
                elapsed = time.monotonic() - start
                if time.monotonic() - last >= 0.15 or sent == size:
                    last = time.monotonic()
                    rate = round(sent / elapsed) if elapsed > 0.15 else None
                    progress(
                        {
                            "phase": "sending",
                            "sent": sent,
                            "bytes_per_second": rate,
                            "eta_seconds": round((size - sent) / rate, 1) if rate else None,
                        }
                    )
            proc.stdin.close()
            progress({"phase": "awaiting_receipt", "eta_seconds": None})
            code = proc.wait(45)
            if code == 4:
                raise Intervention("file_conflict")
            if code or proc.stdout.read(16) != b"received\n":
                raise Intervention("uncertain")
        finally:
            if proc.poll() is None:
                proc.kill()


def endpoint(path):
    return "/api/files/local/" + quote(remote_path(path))


def describe(entry):
    analysis = entry.get("gcodeAnalysis") or {}
    return {
        "path": remote_path(entry["path"]),
        "size_bytes": number(entry.get("size")),
        "modified_unix": number(entry.get("date")),
        "estimated_seconds": number(analysis.get("estimatedPrintTime")),
    }


def listing(api, args):
    if "path" in args:
        path = args["path"]
        record = describe(api.request(endpoint(path) + "?recursive=true&force=true"))
        if record["path"] != path:
            raise Intervention("changed_file")
        record["revision"] = api.revision(path)
        return {"files": [record], "truncated": False}
    folder = remote_path(args["folder"]) + "/" if "folder" in args else ""
    results = []

    def visit(entries):
        for entry in entries:
            if entry["type"] == "folder":
                yield from visit(entry.get("children") or [])
            elif entry["path"].startswith(folder):
                yield describe(entry)

    for record in visit(api.request("/api/files/local?recursive=true&force=true")["files"]):
        if len(results) == 500:
            return {"files": results, "truncated": True}
        results.append(record)
    return {"files": results, "truncated": False}


def upload(api, args, update):
    with tempfile.TemporaryFile() as source:
        size = prepare_upload(Path(args["file"]).expanduser(), source)
        h = hashlib.sha256()
        for chunk in iter(lambda: source.read(131072), b""):
            h.update(chunk)
        source.seek(0)
        revision = h.hexdigest()
        if args.get("revision", revision) != revision:
            raise Intervention("changed_file")
        prefix = args.get("destination", "slice").removesuffix(".gcode")
        path = f"{prefix}-{revision[:12]}-{token()}.gcode"
        data = {
            "path": path,
            "revision": revision,
            "total": size,
            "sent": 0,
            "received": False,
            "verified": False,
            "access_id": api.access_id,
        }

        def progress(change):
            data.update(change)
            update(change)

        if (
            api.request("/api/settings").get("folder", {}).get("uploads")
            != "/home/pi/.octoprint/uploads"
        ):
            raise Intervention("unsupported_storage")
        progress(dict(data, phase="sending"))
        try:
            publish(args["host"], path, source, size, revision, progress)
            progress({"received": True, "phase": "verifying"})
            record = listing(api, {"path": path})["files"][0]
            if record["revision"] != revision or record["size_bytes"] != size:
                raise Intervention("changed_file")
            data.update(verified=True, phase="verified", start_request_id=token())
        except Exception as exc:
            if isinstance(exc, Intervention) and exc.args[0] in ("file_conflict", "changed_file"):
                raise
            raise Intervention("uncertain") from None
        try:
            api.request(endpoint(path), {"command": "analyse"})
        except Exception:  # noqa: BLE001 - receipt remains verified if optional analysis fails
            data["warnings"] = [{"code": "analysis_unconfirmed"}]
        return data
