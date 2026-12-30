"""Exercise the real Codex MCP client without a model turn or hardware access."""

import base64
import gzip
import json
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path


def check(client, directory):
    def rpc(method, **params):
        request = dict(id=method, method=method, params=params)
        print(json.dumps(request), file=client.stdin, flush=True)
        for line in client.stdout:
            reply = json.loads(line)
            if reply.get("id") == method:
                if "error" in reply:
                    raise RuntimeError(reply["error"]["message"])
                return reply["result"]
        raise RuntimeError("Codex app-server closed during " + method)

    rpc(
        "initialize",
        clientInfo=dict(name="spoolup_test", version="1"),
        capabilities=dict(experimentalApi=True),
    )
    print('{"method":"initialized","params":{}}', file=client.stdin, flush=True)
    status = rpc("mcpServerStatus/list", serverName="spoolup")["data"][0]
    assert not status.get("toolsError"), status.get("toolsError")
    assert {"preview_model", "prepare_print", "inspect_slice", "show_print", "provision"} <= status["tools"].keys()
    assert not {"preview_print", "upload_file"} & status["tools"].keys()
    assert "resourceUri" not in status["tools"]["inspect_slice"].get("_meta", {}).get("ui", {})
    assert "resourceUri" not in status["tools"]["get_job"].get("_meta", {}).get("ui", {})
    profile = status["tools"]["configure_printer"]["inputSchema"]
    assert not {"oneOf", "anyOf"} & profile.keys()
    assert "prusa-mk25" in profile["properties"]["preset"]["enum"]
    assert "nozzle" in profile["properties"]["profile"]["required"]
    assert "wait_seconds" in status["tools"]["operation_status"]["inputSchema"]["properties"]
    uris = {item["uri"] for item in status["resources"]}
    assert uris == {"ui://spoolup/" + v for v in ("setup", "preview", "monitor")}
    for uri in sorted(uris):
        app = rpc("mcpServer/resource/read", server="spoolup", uri=uri)["contents"][0]
        assert app["uri"] == uri and "ui/initialize" in app["text"]
    thread = rpc("thread/start", ephemeral=True, cwd=directory)["thread"]
    result = rpc(
        "mcpServer/tool/call",
        server="spoolup",
        threadId=thread["id"],
        tool="operation_status",
        arguments={"operation_id": "synthetic-missing"},
    )
    assert result["structuredContent"]["error"]["code"] == "unknown_operation"
    model = Path(directory) / "fixture.stl"
    model.write_text("solid test\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendsolid")
    preview = rpc(
        "mcpServer/tool/call", server="spoolup", threadId=thread["id"],
        tool="preview_model", arguments={"host": "demo", "file": str(model)},
    )
    assert preview["structuredContent"]["geometry_available"]
    assert preview["_meta"]["mesh"]
    sliced = Path(directory) / "sample.gcode"
    sliced.write_text("G1 X1 Y1 Z0.2\n;TYPE:Perimeter\nG1 X8 E1\n")
    args = {"host": "demo", "file": str(sliced)}
    quiet = rpc("mcpServer/tool/call", server="spoolup", threadId=thread["id"],
                tool="inspect_slice", arguments=args)
    assert quiet["structuredContent"]["path_types"] == ["perimeter"]
    assert "layers" not in (quiet.get("_meta") or {})
    review = rpc("mcpServer/tool/call", server="spoolup", threadId=thread["id"],
                 tool="prepare_print", arguments=dict(args, request_id="test-only", preview_only=True))
    assert review["structuredContent"]["phase"] == "preview_only"
    assert review["_meta"]["prepare_ticket"] and review["_meta"]["layers"]
    model.write_text("solid test\n" + "vertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\n" * 23000 + "endsolid")
    large = rpc("mcpServer/tool/call", server="spoolup", threadId=thread["id"],
                tool="prepare_print", arguments=dict(args, model=str(model),
                                                     request_id="large-test-only", preview_only=True))
    geometry = json.loads(gzip.decompress(base64.b64decode(large["_meta"]["preview_gzip"])))
    assert geometry["layers"] == review["_meta"]["layers"]
    assert len(geometry["mesh"]) > 1_000_000
    assert large["_meta"]["prepare_ticket"] and large["_meta"]["start_request_id"]
    print("Codex verified quiet inspection and preview-only preparation without printer access.")
    print("Codex received the synthetic model in preview metadata.")
    print("Codex discovered show_print, read three Apps and returned the expected synthetic error.")


def timeout(*_):
    raise TimeoutError("Codex integration check timed out")


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, timeout)
    command = Path(sys.executable).with_name("spoolup-mcp").absolute()
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "config.toml"
        config.write_text('[mcp_servers.spoolup]\ncommand = ' + json.dumps(str(command)) + '\n')
        with subprocess.Popen(
            ["codex", "app-server"],
            cwd=tmp,
            # Keep SpoolUp's durable request IDs out of the user's home too.
            env=dict(os.environ, CODEX_HOME=tmp, HOME=tmp),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as client:
            signal.alarm(45)
            try:
                check(client, tmp)
            finally:
                signal.alarm(0)
                client.terminate()
