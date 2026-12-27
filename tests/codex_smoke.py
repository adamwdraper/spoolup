"""Exercise the real Codex MCP client without a model turn or hardware access."""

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
    assert len(status["tools"]) == 27 and "provision" in status["tools"]
    profile = status["tools"]["configure_printer"]["inputSchema"]
    assert not {"oneOf", "anyOf"} & profile.keys()
    assert "prusa-mk25" in profile["properties"]["preset"]["enum"]
    assert "nozzle" in profile["properties"]["profile"]["required"]
    assert "wait_seconds" in status["tools"]["operation_status"]["inputSchema"]["properties"]
    uris = {item["uri"] for item in status["resources"]}
    assert uris == {"ui://spoolup/" + v for v in ("setup", "preview", "transfer", "monitor")}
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
    print("Codex discovered 27 tools, read four Apps and returned the expected synthetic error.")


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
            env=dict(os.environ, CODEX_HOME=tmp),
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
