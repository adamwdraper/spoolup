# Troubleshooting

For MCP registration, transfer, event, camera and session issues, see [MCP troubleshooting](mcp.md#troubleshooting).

## Recovery decisions

Read the terminal event before choosing a next step. If the stream ends unexpectedly, treat any unconfirmed write, account change or connection request as uncertain.

| Outcome | Meaning | Safe response |
| --- | --- | --- |
| `not_started` | The requested operation stopped before its main action | Resolve the prerequisite. Respect cancellation and require new approvals. |
| `failed` | A check or operation returned a definite failure | Use the diagnostic. A failed verification after imaging may leave a modified card. |
| `partial` | A stage succeeded with work or a blocker remaining | Preserve confirmed results. Inspect live state and continue only the missing work. |
| `completed` | This command reached its intended endpoint | Check what it verified before claiming readiness. |
| `uncertain` | A change may have occurred without confirmation | Stop. Verify independently before further action. |

On unsuccessful terminal events, `error.outcome` repeats the outcome. `error.retryable` concerns repeating the same operation. It is conservative and only allows safe discovery checks. `human_action_required` signals that the agent needs user involvement for recovery. A later command may still require local approval. Never replay erase, account creation, profile changes or a connection automatically.

- **Card** — For `ejection_unconfirmed` confirm safe ejection in Finder before removal. For missing write confirmation or verification failure, do not boot the card. Never rerun installation to obtain diagnostics.
- **First boot** — Check power and network or use `./setup find octopi --wait 300 --json`. If SSH shows an inactive service, investigate OctoPrint first. A private IP can help discovery but cannot verify identity.
- **Setup interrupted** — Start with `./setup status --json`. Use `inspect` on a trusted Pi. Continue with `onboard` only for a requested unfinished setup and matching login. Leave existing credentials and configuration intact.
- **Connection uncertain** — Check `connection_state` for the last observation. Serial detection can outlast the 60-second polling window. Use `printer verify` with the original hostname and port. Do not reconnect, disconnect or change profiles while a job may be active. Resolve current health issues separately from historical events.

## SSH identity

**Changed SSH identity.** A previous installation may have used the same name. A changed key can also mean the wrong device. Stop and check the physical Pi and hostname. Compare the current host fingerprint with a trusted record or check it independently from the Pi’s own trusted console. Use the key configured for that installation.

- **SpoolUp pairing** — Run `ssh-keygen -lf /etc/ssh/spoolup_ed25519.pub`.
- **Legacy installations** — For the default Ed25519 host key, run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

A Linux computer can also read the corresponding public key from the powered-off Pi’s root filesystem mounted read-only. The Mac’s SpoolUp client key identifies the Mac, not the Pi. A network scan alone cannot establish trust. Only after independent verification should the owner authorize replacing the specific stale SSH entry. Never disable verification, automatically remove keys or rewrite the card.

## Recovery and privacy

If the write fails, wait for disk activity to stop and eject safely. Do not initialize Linux partitions if macOS asks. Retrying requires a new review. Rewriting cannot restore erased files. If discovery times out, check power, Wi-Fi and router leases. Try the private IP before rewriting. Discovery uses HTTP on a trusted LAN and checks page markers, which cannot authenticate a device.

Import requests only the currently connected network. SpoolUp checks the system Keychain first and checks your user Keychain only if the entry is missing. macOS may still request your login credentials. The helper sends a derived network key over a local private pipe. Treat that key like a password. The first-run file contains a pairing secret, a password hash and, for Wi-Fi, a network key. Protect the card and computer. Normal completion removes temporary files. An abrupt shutdown can leave them behind.

### macOS authorization

The writer opts into [Imager 2.1.0’s authopen fallback](https://github.com/raspberrypi/rpi-imager/blob/v2.1.0/src/mac/file_operations_macos.cpp) for that process only. The goal is one disk approval per installation. Upstream notes a Tahoe compatibility issue with authopen file descriptors. A failure stops installation without a second authorization attempt. Keep verification and ejection enabled. Do not boot a card after a failed write.
