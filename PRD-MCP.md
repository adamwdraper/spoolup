# SpoolUp MCP · Product requirements

**Next release** · [Vision](VISION.md) · [Setup release checks](docs/development.md#setup-release-checks) · [CLI reference](docs/onboarding.md#command-reference)

## The outcome

A maker can ask an agent to get a printer online, preview a slice, print the chosen version and report how the job ended. The conversation stays open through setup, transfer and monitoring. The maker handles physical tasks and native permissions. Someone with a working printer can skip straight to printing.

In the original 24-turn World Cup trophy conversation, the agent found, scaled and sliced the model and diagnosed a priming move outside the print area. The maker still had to log into OctoPrint, relay temperatures, move files and ask repeatedly whether the upload worked. The conversation ended with the corrected file on the Pi and no confirmed print start. **This release succeeds when the agent can verify the outcome of that specific print.**

## Scope and decisions

Build one local Model Context Protocol (MCP) server with three deliverables, in order.

1. **Foundation and setup parity.** Install once, connect from an agent and use the functionality already in SpoolUp.
2. **Printing and print management.** Transfer a slice, start and control the intended job, read live state and follow the job to a verified outcome.
3. **Custom components.** Preview the slice, follow transfer progress and monitor the printer inside the conversation.

The first target is a Mac running a local MCP client and a managed Pi with OctoPrint 2.0.3. Start with Codex Desktop and test portability in Claude Desktop and a text-only client. Record actual client versions and supported features. Other printer profiles should work through discovery. Support for other backends and remote hosting can follow demonstrated demand.

The maker and agent decide how much to delegate. A clear “print this one” can lead directly to a tool call. SpoolUp has no conversational approval script, mandatory review screen or extra Start click. Preserve host permissions, existing native setup approvals and printer interlocks. Provisioning and onboarding still end before printing. Only the new job tools initiate or change prints.

The agent uses its current tools for model search, interpreting filament photos, slicing, comparing settings, diagnosing warnings and preparing corrections. OctoPrint owns files, jobs and machine state. SpoolUp provides access, execution, evidence and interactive views. Before adding a tool, identify what the agent cannot already accomplish reliably.

## 1 · Foundation and existing functionality

### Installation and runtime

- Provide one documented invocation to install and register SpoolUp for a selected supported local client. Show what changed and verify discovery. Repeat installation without duplicate registrations. Removal leaves other client settings, printer configuration and credentials intact.
- Launch on demand over standard input and output. Reserve stdout for MCP messages. Initialization and tool discovery work offline without credentials or hardware. No separate skill, cloud account, public listener, new Pi service or always-running Mac daemon.
- Share the existing Python operations with the CLI and wizard. Separate operation results and progress from terminal rendering. Preserve current CLI flags, exit codes, output schemas and local approvals. New printing tools need no duplicate CLI.
- Use verified SSH and locally approved credentials for protected access. Scope session reuse to the authorized host and user. Close sessions, forwards and subscriptions on expiry, logout or shutdown. Never switch identities silently. Keep credentials, private paths and raw device responses out of tool results, logs and component state.

### Coverage of the existing product

The proposed names below give implementers a starting contract. Preserve the behavior and relevant inputs of each [existing command](docs/onboarding.md#command-reference). Native dialogs and terminal interactions stay on the Mac.

| Existing entry point | MCP surface | Acceptance condition |
| --- | --- | --- |
| `status`, `find` | `get_status`, `find_printer_host` | Preserve host selection, bounded discovery, SSH checks, optional authenticated detail and fresh-card evidence. Discovery never enrolls or writes. |
| `check`, `verify` | `check_setup`, `verify_image` | Inspect prerequisites and card, verify cached or supplied images and report download progress. |
| Bare `spoolup`, `install`, `provision` | `install_image`, `provision` | Keep short installation and full provisioning distinct. Support Wi-Fi or Ethernet, overrides and waits. Preserve exact-card approval, verified ejection and first-boot handoff. |
| `inspect`, `onboard` | `inspect_octoprint`, `onboard_octoprint` | Inspect without changing setup. Pair or resume authorized setup without replacing accounts or replaying installation. |
| `printer detect`, `printer configure` | `detect_printers`, `configure_printer` | Preserve candidate selection, preset and reviewed structured profile input, preview, conflict handling and read-back. |
| `printer connect`, `printer verify` | `connect_printer`, `verify_printer` | Preserve local connection review, port and baud selection, one connection attempt, idle verification and health-only mode. Monitoring works independently of idle verification. |
| `open`, `credentials` | `open_dashboard`, `show_credentials` | Open the dashboard with the existing tunnel option or show credentials locally. Return only handoff status and a way to close an active tunnel. |
| `--wizard`, `ssh` | Local handoff | Offer the existing visible wizard or managed SSH terminal on request. Keep interactive input and SSH command passthrough in the existing CLI. No remote shell tool. |
| `help`, `schema` | MCP discovery and schemas | Publish effects, prerequisites, inputs, output shapes and local interactions without invoking operations. |

The developer-only reset procedure stays outside MCP. Preserve the independent CLI for recovery if MCP cannot start.

### Common tool contract

- Publish typed inputs and results, a concise text fallback and stable error codes. Reuse the [existing outcome and verification vocabulary](docs/onboarding.md#interpreting-a-terminal-event). Return target identity, observation time, warnings and confirmed partial progress where relevant.
- Make long operations observable during local approvals, card transfer and upload. Expose progress and waiting reasons through MCP notifications when supported. Provide a bounded status read for hosts that cannot keep a call open. Rechecking status must never repeat the operation.
- Distinguish cancellation of a tool call from cancellation of a print. If a write may already have happened, report uncertainty and reconcile from live evidence. Never replay an uncertain write, connection or job action automatically.
- Keep each operation bound to its intended host. Serialize conflicting changes to the same target. Reject stale targets and duplicate submissions without repeating physical actions. A returning conversation reads current state before making claims about prior work.

**Milestone exit** — A test client starts the installed server, initializes, lists tools, validates schemas and calls them with synthetic dependencies. Compare results, effects and approval calls with the existing CLI for every row. Exercise fresh, paired and interrupted setup, cancellation, changed identity and cleanup. The existing CLI and wizard suite stays green.

## 2 · Printing and print management

All job operations work from conversation without opening a component. Select the configured host explicitly when ambiguous. Report unsupported capabilities and missing permissions individually so a missing camera never disables printing.

| Proposed tool | Inputs | Required result or effect |
| --- | --- | --- |
| `get_printer` | Host | Active profile, dimensions, tools, heaters, connection, current faults, available storage and camera capabilities. Distinguish current readings from historical errors. |
| `get_job` | Host | Selected file, active job identity when known, state, percent, elapsed time, ETA and estimate source, actual and target temperatures, timestamp and freshness. Preserve zero and represent missing values as unknown. |
| `list_files` | Host, optional folder | Bounded list of remote paths, sizes, modification times and available revision or analysis data. Disclose truncation. Keep duplicate basenames distinct. |
| `upload_file` | Host, local sliced file, optional destination | Stream one file. Expose a transfer ID as soon as the upload begins. Allow read-only status checks by ID during transfer, server receipt and verification. Upload alone leaves selection and printing unchanged. |
| `start_print` | Host, exact remote file and revision, request ID | Select and start the requested revision through OctoPrint. Return acceptance and observed job identity separately. An existing remote file can be used without upload. |
| `control_print` | Host, expected job, pause, resume or cancel, request ID | Apply the named action once to the matching job. Return the observed transition or an explicit pending, rejected or uncertain result. Never toggle blindly. |
| `monitor_print` | Host, job reference, bounded wait or sample limit | Return job-specific updates, faults and terminal evidence. Allow the agent to resume observation from a fresh read. Ending observation leaves printing alone. |
| `get_camera` | Host, configured camera if several exist | Return an authorized, timestamped snapshot or clear unavailability. Expose private live viewing only where supported. Never accept arbitrary camera URLs. |

### Decisions to prove early

1. **File identity and conflicts.** OctoPrint 2.0.3 checks for a name collision before [saving with overwrite enabled](https://github.com/OctoPrint/OctoPrint/blob/2.0.3/src/octoprint/server/api/files.py#L858-L901). Prove a transfer strategy that preserves existing files under concurrent uploads. Test unique revision names and content verification. A preflight listing or matching byte count alone cannot establish this. Treat unresolved collision protection as a release blocker for the trophy transfer.
2. **Job identity and duplicate starts.** Demonstrate how to distinguish successive prints of the same file and detect a changed selection. Test duplicate delivery, a lost response and a process restart. If identity or execution cannot be verified, return unknown and the evidence available. Never infer a successful start from an HTTP acknowledgment.
3. **Completion and delivery.** Tie completion, cancellation or failure to the tracked job. Idle, disconnect and 100% progress alone do not establish success. The agent uses the host’s notification or scheduling features. Expose enough evidence to reconcile on return and disclose when later delivery is unavailable. No SpoolUp scheduler, secondary queue or history database.

**Milestone exit** — Exercise a complete simulated job and a second run of the same file. Test pause, resume, cancel, replacement files, concurrent uploads, stale controls, lost responses, access expiry and interrupted observation. Require zero unintended starts, duplicate changes or false completion reports.

## 3 · Custom components

Deliver three MCP Apps views. Use the same tools and target references as chat. Expose components as optional presentation resources. A client without interactive rendering receives equivalent facts and actions through text. Closing a view releases its resources without cancelling the underlying job.

| View | Interaction | Acceptance condition |
| --- | --- | --- |
| Print preview | Rotate the model on the configured bed, inspect layers and compare supplied slice estimates. Highlight a move or warning identified by the slicer or agent. | Show the exact revision, distinguish model geometry from sliced motion and handle missing preview data. Reuse existing viewers or slicer output. No independent slicing or G-code analysis engine. |
| Transfer and start | Show destination, revision, a live progress bar, bytes sent and total, transfer rate and estimated time left when measurable. Show receipt and verification separately. Offer Start for the chosen revision. | A user can see whether the upload arrived. A stale view refreshes when the file changes. Clicking Start and asking in chat cannot launch the same request twice. |
| Live monitor | Update job state, progress, ETA, actual and target temperature traces, last update, faults, camera and available job controls as the print runs. | Mark stale data clearly. Recheck job identity before actions. Stop camera delivery on close. Show timestamped snapshots when live video is unavailable and keep all other controls usable without a camera. |

Provide a preview tool that accepts a local model or slice reference and optional slicer metadata. Return a resource tied to that revision plus a text summary. Transfer and monitor views consume the existing file and job tool results. Treat remote names and labels as data. Keep local file access scoped to the requested artifacts.

### Live updates

While a view is visible, it must update in place without a new prompt, model turn or manual refresh. The maker can keep chatting about something else. Use host-supported events or [read-only polling through the MCP Apps bridge](https://apps.extensions.modelcontextprotocol.io/api/documents/Patterns.html#polling-for-live-data). Reuse the authorized session. A refresh never starts an upload or changes a job.

| Active view | Default refresh target on a healthy connection |
| --- | --- |
| Transfer | Render before the upload finishes. Update at least once per second during transfer and show each change of phase through verification, failure or uncertain outcome. Sending 100% of bytes alone does not confirm receipt. |
| Print monitor | Refresh immediately on opening, then at least every five seconds. Reflect changes made in OctoPrint or chat, including pauses, faults and the verified final outcome. |
| Camera | While the camera is open, use private live video where supported. Otherwise refresh timestamped snapshots every five seconds and label them as snapshots. A missing camera leaves job updates running. |

Show the last successful observation for each source. After two missed refresh intervals, mark that source stale and suspend its estimates. Label a disconnected feed immediately when detected. Keep the last image visibly dated. Bound retries, avoid overlapping requests and ignore out-of-order responses. On recovery, refresh the target identity and state before enabling controls. If access expires, stop polling and surface the need to sign in.

Pause refreshes and media when hidden. Fetch fresh state on return. Release timers, subscriptions and streams on close. Stop tracking a transfer or job when its outcome is confirmed. Closing a view leaves the transfer or print alone. Background notification delivery remains a separate host capability.

### Component acceptance tests

Use a simulated clock, a slow transfer and changing printer and camera fixtures. Leave the agent idle and verify multiple updates in the same view at the target intervals. Change the job from outside the view, interrupt one data source, restore it, then hide, reopen and close the view. Assert correct timestamps, isolated stale indicators, no duplicate actions and no further view requests after close.

Prototype local media delivery and component refresh during the foundation milestone. Test keyboard access, narrow layouts, loading, stale, error and disconnected states. Verify that neither credentials nor a public webcam endpoint are needed in the view. Record measured refresh intervals, video support and any host limitations in the client compatibility table.

**Milestone exit** — Demonstrate all three views in a supported desktop host and complete the same job in a text-only client. Verify a component and a chat request share the same state and operation handling.

## End-to-end acceptance test · World Cup trophy

Test the complete experience with an agent, its existing tools and SpoolUp. The prompts describe one conversation. They do not prescribe a tool sequence or require trophy-specific code.

| Maker’s request or event | What must happen |
| --- | --- |
| “Get my printer online.” | A fresh card goes through native approvals and physical handoffs. A paired printer skips setup. Neither path starts a job. |
| “Find a World Cup trophy. Let’s try four inches.” | The agent uses the confirmed MK2.5 profile and scales to 101.6 mm. It resolves the previous ABS preset against the maker’s yellow 1.75 mm Tough PLA and confirmed 0.4 mm nozzle. |
| “Can I see it? Does it need supports?” | The agent presents the slicer’s preview and answers from its output. The reference slice has 0.15 mm layers, 12% infill, no supports, about 22.2 g and 2 h 44 min. Other slicer versions may differ. |
| The model fits but a priming move reaches Y = −3 mm. | The agent uses the profile limits, warning and existing inspection tools to identify the move before starting. It preserves the original, prepares and checks a corrected revision and leaves OctoPrint’s volume detection enabled. |
| “Is the upload going?” | In the interactive client, watch the corrected file progress from transfer through verification without a follow-up prompt. In text, report measured progress or explain what is unknown. Identify and verify the corrected remote file without a Finder drag, manual dashboard login or duplicate upload. |
| A cold garage, MINTEMP BED and local preheating | The agent distinguishes the earlier fault from current connection status and separate nozzle and bed readings. It explains gaps and refreshes after recovery without asking the maker to relay observable data. |
| “Loaded and ready. You print it please.” | Start the corrected file once through MCP and confirm the matching active print from OctoPrint. No dashboard handoff or duplicate approval. |
| “How’s it going? Show me. Tell me when it’s done.” | Show progress, ETA, temperatures and the available camera view. In the interactive client, verify that the same view keeps updating while the maker chats about something else. In a host with delivery support, the maker receives one notification for the verified outcome of that job. Test unavailable delivery separately. |

### Definition of done

- Replay the trophy scenario from a blank card and from a paired printer, with and without components. Use synthetic hardware, a deterministic slice and simulated job events. Repeat the printer operations with a second profile to catch assumptions about the Prusa.
- After initial access, a normal run requires zero dashboard handoffs, manual transfers or repeated credential prompts within the authorized session. Count physical tasks and native approvals separately. Capture tool calls, elapsed setup time and repeated questions in the [agent evaluation scorecard](docs/agent-evaluations.md).
- Deliver installation and removal instructions, tool schemas, component examples, troubleshooting and a compatibility table. Update agent guidance when job control ships so setup restrictions remain scoped to onboarding and the new tools are discoverable.
- Run the repository suite, protocol tests, component tests and the failure cases in each milestone. Review logs and outputs for secrets. Record automated results, fresh conversations, client demonstrations and separately authorized hardware checks independently. No live print is part of automated testing.

### Out of scope

A new slicer, printing advice engine, AI runtime, standalone dashboard, generic REST or shell proxy, per-endpoint CLI wrappers and mandatory background services. A missing host feature warrants an explicit limitation before another subsystem.
