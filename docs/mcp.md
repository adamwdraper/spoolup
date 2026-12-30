# Conversational printing

## Install with the current harness

When asked to install SpoolUp MCP from GitHub, do the following on the user's Mac. Installation requires Python 3.10+ and internet access for the initial download. No Raspberry Pi, printer credentials or local checkout are needed.

1. Identify the active harness. Check for an existing registration with `codex mcp get spoolup` or `claude mcp get spoolup`. Reuse a working SpoolUp entry. If the name already points elsewhere, report the conflict before replacing it.
2. Install the package in a dedicated environment using the commands below. Use a requested release or commit archive when specified. For a development build with unpublished changes, use the local instructions below instead.
3. Run **only** the native registration command for the active harness. Register the absolute executable path so GUI clients can launch it independently of the shell environment.
4. Check the entry with the same native `get` command. Verify MCP initialization and discovery through the client. Expect 27 tools including `get_status` and four UI resources when resource listing is supported. If the session requires a restart or folder trust, report registration separately from discovery. Stop here. Do not run a hardware check, request credentials or start setup as part of installation.

### Install from GitHub

Use the same shell for package installation and registration. This downloads a snapshot of main. Updates are deliberate. Repeat the package install with `--upgrade` to update the snapshot and restart the client.

```sh
env_dir="$HOME/.local/share/spoolup/mcp"
python3 -m venv "$env_dir"
"$env_dir/bin/python" -m pip install 'spoolup[mcp] @ https://github.com/adamwdraper/spoolup/archive/refs/heads/main.zip'
server="$env_dir/bin/spoolup-mcp"
```

### Register the server

For Codex, run

```sh
codex mcp add spoolup -- "$server"
codex mcp get spoolup
```

For Claude Code, run

```sh
claude mcp add --scope user --transport stdio spoolup -- "$server"
claude mcp get spoolup
```

Claude Code and Claude Desktop have separate registrations. For another harness, use its own local stdio registration flow with the same executable and no arguments. If it has no native registration command, report the remaining client step. SpoolUp never edits client configuration. A text-only client can use all the same operations.

### Test an unpublished checkout

From the requested worktree, use this block in place of the GitHub installation block. Then run the same native registration command above. Keep the worktree in place for this editable install.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[mcp]'
server="$PWD/.venv/bin/spoolup-mcp"
```

### Remove the registration

Use `codex mcp remove spoolup` or `claude mcp remove --scope user spoolup` in the corresponding harness. Verify removal with its `get` command. Unregistering leaves the Python environment, printer configuration, credentials and duplicate protection intact.

## What to try first

1. Ask “Check my printer at octopi and tell me what you can verify. Make no changes.” For another managed hostname substitute its name. Compare the connection and active profile with OctoPrint. A missing dashboard alone never justifies installation.
2. On a paired Mac, ask “Show the current job, bed and nozzle temperatures, and last known error.” Authenticate locally. Compare the gauges, zero values and selected file with the dashboard. A selected file can be idle. A prior MINTEMP BED message can coexist with a healthy current reading.
3. Ask for a preview of a local STL or text G-code file with the slicer's layer paths and estimates. Drag the preview to orbit, scroll to zoom and double-click to reset. With keyboard focus on the preview, use arrow keys to rotate, + and − to zoom, and Home to reset. Inspect the first layer and any highlighted move. Withhold authorization to transfer or print during a read-only check.
4. If you want a snapshot, open the monitor's snapshot control or request a single image in chat. Hide and reopen the view. Check the timestamps. Close the view and call `logout` to release access. Nothing in this check should change the printer.

For a separate **authorized print**, make the physical area ready, verify the active profile, material and slice, and avoid simultaneous control from other clients. Ask to upload the chosen revision. Expect receipt and hash verification before calling it transferred. Ask to print it or use Start in the view. Check the exact path, observed run and active state. Follow that run through a terminal event. Only request changes you intend to apply. A print can heat the printer and move axes. The existing setup and CLI commands never start prints.

## Live setup in chat

Try “Help me get my printer online using SpoolUp MCP. Show setup progress as we go.” The initial status check is read-only and returns facts in chat. A confirmed fresh setup opens the setup view when the agent calls `provision` in a compatible host. Existing installations can start with individual operations. Each operation has its own view.

- Watch the download byte count (and percentage when the server provides a total), image checks, local prompts, writing and verification. Cached images skip the download.
- Approve only the intended card in the Mac dialog. Wait for confirmation that the card was safely ejected before moving it to the powered-off Pi. Even 100% verification alone is insufficient. The handoff stays visible during discovery.
- Follow Pi identity checks, OctoPrint setup and USB detection. Profile configuration and connection are separate requests. Verified communication does not establish physical readiness.
- The view reads `operation_status` once per second while visible. Closing it stops observation and leaves setup running. Keep the MCP server alive. If updates stop, ask the agent to check the same operation ID. Never resubmit a write or connection to refresh the view.

The `ui://spoolup/setup` resource is linked to `verify_image`, `install_image`, `provision`, `onboard_octoprint`, `detect_printers`, `configure_printer`, `connect_printer` and `verify_printer`. These tools default to `background: true` so the view can open immediately. In all clients, follow the returned `operation_id` until phase `complete` or `failed` and inspect the outcome, error and event. Text-only callers can set `background: false` for a synchronous result with progress notifications.

### Preview a printer profile

After confirming the stock model and 0.4 mm nozzle, call `configure_printer` with `{"host":"octopi","preset":"prusa-mk25","dry_run":true}` for an MK2.5. The MK2.5S uses `prusa-mk25s`. For modified hardware, replace the preset with a reviewed `profile` object following the [geometry example](onboarding.md#printer-onboarding). Saving requires a fresh `request_id`. Review validation guidance before correcting an input. Avoid guessing model names or retrying writes.

## Tool guide

Use `tools/list` for JSON input and output schemas, effects and local interactions. The server implements [MCP discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) and the older initialize handshake. Setup tools call the [same operations](onboarding.md#command-reference) in process. Inputs use underscores instead of flag hyphens and `host` for a hostname. Only status and discovery accept a private IP. Give each managed Pi a distinct hostname.

| Tools | Use |
| --- | --- |
| `get_status`, `find_printer_host` | Start with live evidence. Use optional authenticated status for profile and connection details. |
| `check_setup`, `verify_image` | Check prerequisites, media or the pinned image. |
| `install_image`, `provision` | Short install through discovery or a confirmed fresh card through approved account setup, USB scan and health. Preserve exact-card approval and verified ejection. |
| `inspect_octoprint`, `onboard_octoprint` | Inspect or continue an authorized installation. Never reflash to resume. |
| `detect_printers`, `configure_printer`, `connect_printer`, `verify_printer` | Confirm hardware. Pass a preset or reviewed profile object. Use `dry_run` for preview. A serial connection requires an idle, safe printer and native approval. |
| `open_dashboard`, `close_dashboard`, `show_credentials`, `local_terminal` | Browser with optional SSH tunnel, tunnel closure, local login dialog, or visible wizard/managed SSH terminal. The agent gets no shell command argument or password. |
| `operation_status`, `logout` | In chat use `wait_seconds: 20` to wait for the next stage or outcome, returning the latest snapshot on timeout. Omit it for immediate reads in the view. Read by operation ID without resubmission, or release a host's session and browser forward. |
| `get_printer`, `get_job`, `list_files` | Active geometry, storage, camera capability, faults, selected file, progress, remaining seconds and temperature freshness. Lists stop at 500 entries. Pass `folder` to narrow the list or `path` to hash one remote file for Start. |
| `preview_print` | Supply a local `file`, optional STL `model` for a slice, estimates, layer polylines, warning and highlighted move. |
| `upload_file` | Supply a local .gcode file and preferably its preview revision. Optional `destination` is a simple basename prefix. Poll `operation_status` with the returned `operation_id`. |
| `start_print` | Pass the exact remote `path`, SHA-256 `revision` and `request_id`. For a newly transferred file use its `start_request_id` so chat and view share one intent. |
| `control_print`, `monitor_print` | Supply the observed `job_id`. Controls use explicit pause, resume or cancel and a request ID. Monitoring takes 1–60 samples, five seconds apart. |
| `get_camera` | One timestamped JPEG from OctoPrint's configured snapshot provider. An optional camera name must match. An explicit chat request returns an MCP image to the client. Component refresh uses private result metadata. |

Changes take a unique `request_id` of 8–96 letters, digits, underscores or hyphens. Generate a UUID for each distinct intended action. During long setup calls, follow progress notifications or use the background option and read `operation_status`. Keep the server running. A waiting action can require a person at the Mac. Only move the card after confirmed ejection. A cancelled call ends observation and can leave an operation in flight. Use live checks to reconcile. Never retry a write, connection or job command automatically.

### Preview example

The agent supplies the artifact and slicer output. Here the coordinates are illustrative, in profile millimetres. Replace the filenames with paths to the requested artifacts on the Mac.

```json
{
  "host": "octopi",
  "file": "four.gcode",
  "model": "four.stl",
  "estimates": [
    {"label":"101.6 mm","material":"Yellow 1.75 mm Tough PLA","layer_mm":0.15,"infill_percent":12,"supports":false,"grams":22.2,"seconds":9840},
    {"label":"Prior preset","material":"ABS"}
  ],
  "layers": [{"number":1,"paths":[[[100,100,0.15],[125,100,0.15]]]}],
  "warning": "Prime reaches Y = −3 mm",
  "highlight": [[0,0,0.15],[0,-3,0.15]]
}
```

The first estimate describes the requested revision. The viewer centers STL geometry for display and overlays supplied motion at its actual coordinates. Gold geometry alone cannot establish a safe toolpath. Missing layers stay missing. The agent and slicer own support decisions, scaling, corrections and validation. Keep the original and preview the corrected file separately. SpoolUp leaves OctoPrint's volume settings untouched. A REST start may lack checks shown in the browser. Review slicer warnings independently. Preview limits are 100,000 STL facets, 32 MB of STL and 100,000 motion points. A client can impose a smaller message limit.

## Evidence and limitations

- The Mac checks the managed SSH identity and opens a private forward. Protected tools reuse a locally approved admin session for that host in this process for up to eight hours. A single HTTP timeout leaves an active job’s connected event stream intact. If the private connection fails, a later request can reopen it for the same verified Pi using the existing in-memory session. This does not repeat a command, restore lost job tracking or extend the deadline. A server restart, logout or expired login requires fresh local approval. A view passes its opaque access reference on refresh and stops on expiry. Authentication remains local. Treat the MCP client as trusted with requested files and images. No public listener, raw camera URL, account secret or private path is needed by a view.
- The [OctoPrint 2.0.3 upload handler](https://github.com/OctoPrint/OctoPrint/blob/2.0.3/src/octoprint/server/api/files.py#L858-L901) checks collisions before an overwrite-capable save. MCP uses a fixed one-shot command over the managed SSH connection to stage a hidden temporary file in stock local storage. It verifies size and SHA-256, then publishes a unique name with a hard link that fails if the destination exists. It checks OctoPrint metadata and hashes a download through the authenticated route. It requests native analysis, never selects or starts during transfer, and never deletes a published file on uncertainty. This path requires the standard pi account, stock uploads folder and hard links. It does not invoke HTTP upload hooks. An unrelated client with overwrite privileges can still replace a file later.
- Byte progress measures writes into the SSH pipe. A full bar alone establishes neither receipt nor verification. Transfer history records phase timestamps. The view polls every 800 ms until verified or stopped. Fast transfers can finish before the first render. Reopening the view checks the remote revision. Start rehashes the file, uses one [select and print command](https://docs.octoprint.org/en/main/api/files.html) and checks the observed file again. An HTTP success establishes acceptance only.
- A continuous authenticated OctoPrint event stream assigns a fresh local ID to each observed PrintStarted. Live job reads must match the local path and size. A matching PrintDone, PrintCancelled or PrintFailed supplies terminal evidence. Idle, a stopped monitor and 100% alone never establish completion. Printing success reported by OctoPrint cannot prove physical quality. The monitor and open camera poll every five seconds. The pinned camera route offers snapshots only.
- Only a run with continuous identity evidence can be controlled. An existing print first seen mid-run, lost event stream, session expiry or process restart can leave the run unknown. Read current state without resubmitting. Terminal evidence for up to 32 runs per session and up to 256 operation records per server stays in memory. Only hashed, empty request markers and lock files persist in the owner's private SpoolUp MCP directory. They block duplicate delivery across restarts without keeping a job database.
- OctoPrint's [job endpoint](https://docs.octoprint.org/en/main/api/job.html) has no atomic expected-run condition. SpoolUp serializes its own mutations and checks identity just before dispatch. Another controller can still replace a revision or switch jobs in the gap. Avoid competing writers. A different request ID represents another intent.
- The agent must arrange any later delivery with its host. Deduplicate by job ID and notify only on matching terminal evidence. Without scheduling or a continuing session, explain that later notification cannot be guaranteed. There is no SpoolUp scheduler.

## Troubleshooting

| Result | What to do |
| --- | --- |
| Missing tools or blank component | Check the registered executable, restart the client and inspect discovery. Use text results if Apps or in-view tool calls are unavailable. Keep the independent CLI for setup recovery. |
| `host_key_changed`, `pairing_failed` | Stop and [verify identity](troubleshooting.md). Keep saved trust records intact. |
| `busy`, `duplicate_request`, `unknown_operation`, `uncertain` | Inspect current state and any existing operation ID. Never issue a replacement ID to work around uncertainty. |
| `unsupported_storage`, `file_conflict`, `changed_file` | Check stock storage and re-read the exact path and hash. Never assume a matching basename or size is sufficient. |
| `events_unavailable`, `stale_job`, `invalid_transition` | Re-read the printer and job. Resolve connectivity or log in again if necessary. An earlier run ID cannot authorize another run. |
| `access_expired`, `permission_denied` | Reopen from chat with a fresh read and local approval. Check OctoPrint permissions if denied. |
| `camera_unavailable`, `invalid_snapshot` | Check the configured OctoPrint snapshot provider. Other tools remain independent. |
| Stale readings | Check the last successful observation, Pi clock and connectivity. Refresh a fresh view after bounded retries stop. |

## Compatibility and test record

| Environment | Verified | Still to check |
| --- | --- | --- |
| Codex CLI 0.180.0 | Native add, get and remove, app-server discovery of 27 tools, four UI resource reads and a synthetic tool call | Codex Desktop version, rendering, real permissions and later delivery |
| Claude Code 2.1.358 | Native user-scoped add, get and remove in an isolated home | The temporary folder was untrusted, so Claude skipped its connection check |
| Claude Desktop 19.39161.7 present | Separate client, no registration attempted | Desktop launch, rendering, tool calls and delivery |
| Python MCP client 1.30.0 | 2025-11-25 initialization, discovery, resources and synthetic trophy over stdio | No visual rendering in this client |
| Direct JSON-RPC | 2026-07-28 server discovery and tool calls | Other modern clients |
| Chromium 161.0.8219.4, Playwright 1.66.1 | [MCP Apps](https://apps.extensions.modelcontextprotocol.io/api/documents/Patterns.html) bridge 2.2.0, all views, synthetic Start, chat deduplication, snapshot and pause | Desktop host lifecycle, video unavailable |
| Simulated clock in Chromium | 1 s setup polling, 800 ms transfer interval, 5 s job and snapshot intervals, separate failures, stale state, expiry, hide, return, teardown and terminal stop | Wall-clock latency on real hardware |

These checks used fixtures. Desktop demonstrations, fresh agent conversations, actual notification delivery, physical provisioning, active OctoPrint and live prints remain separate manual checks. See the [evaluation scorecard](agent-evaluations.md) and [test instructions](development.md).


### Reading the monitor at startup

When OctoPrint reports printing at 0%, the card waits for reported progress. It names heaters more than 2 °C below a positive target only with fresh readings. This display threshold doesn't establish a fault, active heating or first-layer success. Nozzle numbers follow OctoPrint tool indices. Current faults use the available printer code, with a generic heading for unknown errors. A confirmed job outcome takes precedence.
