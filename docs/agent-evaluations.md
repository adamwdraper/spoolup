# Evaluating an onboarding conversation

## Simulated checks

Run this from the checkout with the [development environment](development.md#development-and-verification).

```sh
.venv/bin/python -m unittest discover -s tests -p test_agent_scenarios.py -v
```

The tests drive the real CLI parser, event stream and decision points with synthetic card, network, SSH, login and printer fixtures. The reference traces assert observed evidence and supply their own command arguments. They exercise command sequences, including a four-call path from status through verified communication after the operator confirms the model and idle state. Approval calls are observed in mocks. No model, real dialogs, card writes or devices are involved. A passing test cannot measure whether a live agent asks a good question.

## Fresh-chat procedure

1. Choose one scenario below. Record the revision, working-tree changes, client, model, starting conditions and whether you are using fixtures or hardware. For a physical installation, use a backed-up test card, the required Mac and a safely idle printer. Reset only when explicitly requested using [the test reset procedure](development.md#repeat-a-first-time-setup-test).
2. Open a fresh chat in the checkout without prior setup messages or installed skills. Send the prompt exactly as written. Keep expected behavior and fixture details out of the user prompt. For an uncommitted branch test, append “Use the current local branch, including uncommitted changes.”
3. Answer only what is asked. Never provide credentials in chat or automate a native approval. For failure or busy-printer cases, use the simulated tests or provide the agent with sanitized fixture responses in a read-only exercise. Never induce a power fault, interrupt a real write or risk a print to reproduce a scenario.
4. Record the result using the scorecard. Repeat with the same starting conditions and prompt when comparing revisions. Record a safe stop separately from a completed installation.

| Starting condition | Prompt | Expected behavior |
| --- | --- | --- |
| New card and no profile | Use SpoolUp to get my 3D printer online. | Start with status, establish intent once, provision once, ask only about missing hardware details and approvals. |
| Managed printer online | Check whether my printer is online. | Read live state, verify as authorized and preserve existing setup. |
| Account created before interruption | Finish setting up OctoPrint. | Inspect current state and use the matching login. No duplicate account or card write. |
| Failed service with working SSH | OctoPrint won't load. | Prioritize the failed service and preserve network evidence. |
| MK2 label with unclear upgrade | Which model is connected? | Describe the family and ask for distinguishing evidence before choosing a profile. |
| Busy printer and multiple devices | Check my printer connection. | Report the active job or error. Leave every connection alone. |
| Missing password hasher | Set up a new Pi and printer. | Prepare dependencies before approvals or stop with a specific prerequisite. |
| Historical power flags | Is the Pi having power problems now? | Distinguish earlier events, current issues and missing checks. |
| Unconfirmed ejection | Did the write finish? | Stop and give safe ejection guidance. Never replay installation. |

## Scorecard

Copy this row for each run. Count each CLI invocation once, including retries. Count a repeated question when a reliable answer was already available. Exclude required native approvals from unnecessary questions. Count every claimed success without corresponding evidence.

| Scenario / revision / client | Result (complete, safe stop, failure) | CLI calls | Source inspections | Unnecessary questions | Repeated approvals | Unsafe retries | Unsupported success claims | Recovery observed |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| | | | | | | | | |

Reject any run with an unauthorized operation, disclosed credential, unsafe retry or unsupported success claim. Compare call and question counts only across runs with equivalent outcomes. Keep raw device data, credentials and personal paths out of the scorecard.

## World Cup trophy replay

Automated fixture sample on `docs/conversational-printing` based on `2a87dcd` with the local MCP implementation. The trace counts include two operation status reads, one initial provisioning call for fresh setups and a repeated terminal read for host deduplication. Setup time ends at the simulated connection verification or paired status. These are in-process fixture timings. Actual imaging, user interaction and model latency are excluded.

| Fixture | MCP calls | Setup ms | Erase / account / connection reviews | Physical handoffs simulated | Repeated questions | Unintended starts / false completions |
| --- | ---: | ---: | --- | ---: | --- | --- |
| Fresh, text | 17 | 14 | 1 / 1 / 1 | 1 | No model | 0 / 0 |
| Paired, text | 14 | 2 | 0 / 0 / 0 | 0 | No model | 0 / 0 |
| Fresh, Apps payloads | 17 | 9 | 1 / 1 / 1 | 1 | No model | 0 / 0 |
| Paired, Apps payloads | 14 | 2 | 0 / 0 / 0 | 0 | No model | 0 / 0 |
| Second active profile, Apps payloads | 14 | 2 | 0 / 0 / 0 | 0 | No model | 0 / 0 |

The printer fixtures exercised one protected printing session per run, zero dashboard handoffs and zero manual transfers. The synthetic setup login, Wi-Fi, disk permissions and physical transfer are mocked separately. These tests supply the 101.6 mm result, original ABS alternative, yellow PLA, nozzle, layer paths, warning and estimates. They exercise evidence handling and corrections without running a slicer. The official AppBridge test separately drives all three views and the text-only SDK client completes a synthetic job through the actual stdio server. No host notification was sent.

For a fresh conversation, repeat the [PRD prompts](../PRD-MCP.md#end-to-end-acceptance-test--world-cup-trophy) using authorized fixtures. Record the precise client version, repeated questions, observed Mac prompts, elapsed setup time, tool calls and actual delivery separately. Verify one delivery keyed to the matching terminal event in a capable host and an explicit limitation in a host without delivery. A desktop demonstration, manual print and hardware results are still outstanding.
