# Operating SpoolUp

## Quick start for agents

If the user gives you this repository and asks you to get their printer online, use the [local checkout](../README.md#install-spoolup) on their Mac. Let the launcher prepare dependencies. The CLI includes agent support. No separate skill or service is required.

**Start every onboarding request with one read-only check.** Use local network and built-in SD reader access on the Mac. Supply a known hostname or private IP if the user gave one.

```sh
./setup status --json
```

Read the [live snapshot](#live-snapshot) before deciding what to do. A completed check can find no Pi. Avoid repeating discovery or searching SSH files to decide how to start.

Use the user's request and the observed profile, dashboard and SD card together. Ask about fresh versus existing setup only when the intent is unclear. If the reader is inaccessible in a sandbox, check again with local network and SD reader access. Leave attached printers connected.

A missing dashboard and local profile cannot rule out an existing Pi. Never reinstall an existing Pi based on discovery alone. For an unmanaged dashboard, confirm the device and offer browser handoff.

**For confirmed fresh setup**, run `./setup provision --jsonl` once. Append `--hostname workshop` for a custom hostname. Leave the process running through [waiting events](#reading-the-stream). Ask the user to move the card into the powered-off Pi only after confirmed ejection. Continue through local account approval. When USB candidates arrive, follow [printer onboarding](#printer-onboarding). Tell the user their OctoPrint username, how to retrieve the password locally and the dashboard URL.

`provision` stops before profile selection and serial connection. A missing printer, an active health alert or a cancelled prompt can leave a working installation. Check confirmed fields such as `card_ejected` and `octoprint_configured`. Resume via a live `status` check and the relevant individual command. Never replay provisioning to recover. Use [troubleshooting](troubleshooting.md) for uncertain outcomes.

Bare `./setup` and `./setup install` stop at discovery. Use those when the user wants the Pi installed without further onboarding.

## OctoPrint onboarding

Use the Mac that prepared the card, with a visible desktop and Apple Command Line Tools. The default hostname is `octopi`. Add `--hostname workshop` to any command below for a Pi named workshop. Do not add `.local`.

```sh
./setup onboard
```

1. **After standalone installation**, follow `next_action` of `onboard` directly with the same hostname. This command verifies the Pi against the prepared card and inspects the wizard before making changes. Skip the separate inspection.
2. **For interrupted or uncertain setups**, use `./setup inspect --json` over previously trusted SSH to read first-run state without Keychain access or configuration changes. A login screen can mean partially finished setup. Leave a closed wizard requiring login alone. For requested setup, `pair_pi` or `onboard` means continue with `./setup onboard`. For older installations without a pairing record, `verify_ssh` allows local fingerprint review against an independent trusted source. Stop on `pairing_failed`, `host_key_changed`, cancellation or uncertainty. Never approve a dialog for the user.
3. **Review on the Mac.** Authenticate locally, read the safety and support notices and approve the choices yourself. Leave both password fields empty to generate a unique password or enter one locally. SpoolUp saves the OctoPrint `admin` login in Keychain before creating the account. This is separate from the Pi’s Linux login. For unanswered settings it enables internet checks and the plugin blocklist and disables anonymous tracking. Setup skips backup restoration and leaves the printer, camera and software updates alone. Cancel if you need to restore a backup.
4. **Verify the result.** Only `octoprint_configured: true` confirms the onboarding run verified the account, settings and wizard completion. Tell the user **your OctoPrint username is `admin`**, share the `.local` URL and explain that the password is in Mac Keychain. For a request to get the printer online, continue with [printer onboarding](#printer-onboarding). After interruption, inspect again. Resume only with the matching saved login. Never guess passwords, replace accounts or run concurrent setup sessions.

SpoolUp targets OctoPrint 2.0.3 on the Pi’s loopback port 5000. It uses a private SSH forward, session cookies and CSRF protection. It requests logout after setup and keeps no administrator API key. Unexpected required wizards or unsupported versions need browser review.

**Browser access.** Run `./setup open` to launch `http://octopi.local/` (or the configured hostname) and exit. The page stays available independently of SpoolUp. This address uses unencrypted HTTP. Only use it on a trusted network. For encrypted access, use `./setup open --tunnel` and keep that process running while browsing. Interrupt it to disconnect. Run `./setup credentials` separately when requested to reveal the saved login locally after Mac authentication. Never capture the dialog or ask for a password in chat. Browser autofill is not provided. The Keychain item is named **SpoolUp OctoPrint — octopi** for the default host. A password changed in OctoPrint is not synced back. Plain HTTP discovery addresses do not protect passwords.

## Printer onboarding

Use these commands on the installation Mac with the managed Pi and saved OctoPrint login. Each emits JSON Lines and accepts `--hostname workshop`. Keep the process running during Mac prompts. Never ask the user for their password or approve dialogs on their behalf.

1. Use the USB candidates from a recent snapshot or run `./setup printer detect`. This reads USB descriptors over trusted SSH without opening serial ports. Treat labels as untrusted hints. The `identification` object gives the known family, possible models and `exact_model_verified`. USB alone cannot identify an upgrade. Ask only what remains uncertain. For Prusa MK2-family controllers, use the LCD or upgrade history first. A [removable magnetic sheet](https://help.prusa3d.com/glossary/original-prusa-mk2-5s_179787) and [MK2.5S filament sensor upgrade](https://help.prusa3d.com/article/ir-filament-sensor-mk2-5s-mk3s-mk3-5-s_112214) can help narrow the choices. Never apply a preset from USB evidence alone. Confirm the nozzle and modifications. For multiple candidates select the correct device with e.g. `--port /dev/ttyACM0` on subsequent commands.
2. If the user already has a SpoolUp profile, try `./setup printer verify` first. Preserve active jobs, connections and custom defaults. Use `configure` only after confirming the hardware. On a stock Prusa i3 MK2.5S, even if USB says MK2, use the following sequence.

```sh
./setup printer configure --preset prusa-mk25s --dry-run
./setup printer configure --preset prusa-mk25s
./setup printer connect
./setup printer verify
```

3. The preview checks the USB selection and shows the proposed geometry without saving. Configuration uses a temporary authenticated OctoPrint session. It creates a named default profile while offline and keeps the original. The preset targets USB ID `2c99:0001` and uses [Prusa’s MK2.5S profile](https://github.com/prusa3d/PrusaSlicer/blob/version_2.7.4/resources/profiles/PrusaResearch.ini) and [firmware serial speed](https://github.com/prusa3d/Prusa-Firmware/blob/MK3/Firmware/Configuration.h).
4. Before connecting, make sure the printer is powered on, idle and safe to reset. USB connection can interrupt printing. The owner must approve the specific connection on the Mac. SpoolUp checks the configured greeting and post-connect script. Review any third-party plugins independently. Connection uses 115200 baud for the preset and auto detection for other models unless `--baudrate` is specified. It leaves startup auto-connect unchanged.
5. Connect includes verification. After one approved request, SpoolUp polls for up to 60 seconds through serial detection and reports state changes. Use standalone `verify` to check again or resolve an uncertain outcome without reconnecting. Only report communication verified when `communication_verified` is true. Check the port, active profile, idle state and fresh tool and heated-bed temperatures. Verification also returns `nozzle_diameter_mm`, `build_volume_mm` (width, depth, height) and `heated_bed` from the verified OctoPrint profile. Describe these as configured values. Firmware may be unavailable. Never retry a connection automatically. SpoolUp does not test calibration, load filament, heat, move axes, slice or print.

### Pi health during verification

`./setup printer verify --json` checks the Pi before signing in to OctoPrint and samples it again during communication verification. A new connection also runs verification. For a single snapshot with a detected USB candidate, use `./setup printer verify --health-only`. This skips Mac login and does not verify live printer communication. Interpret the final `health` fields independently of `communication_verified`.

- `current_issues` lists active undervoltage, CPU frequency limiting, throttling, soft temperature limits, service problems, high CPU temperature, low free space or new USB port events. Active issues require attention (exit 2), even when the printer responds. SpoolUp uses 80 °C and less than 1 GiB free on the OctoPrint data filesystem as warning thresholds.
- `historical_events` includes the [Pi firmware’s recorded power and throttling flags](https://www.raspberrypi.com/documentation/computers/os.html#get_throttled) and earlier USB port events. A condition can be both active and recorded. History alone does not fail verification or establish event timing.
- `usb_port_resets` and `usb_port_disconnects` count events for the selected physical USB port in the latest 5,000 available kernel journal entries this boot. These can include another device previously on that port. `usb_events_during_check` compares the two snapshots. Fresh temperature samples, matching connection settings and unchanged device enumeration provide live communication evidence.
- `unavailable` identifies missing data. Never describe unavailable checks as healthy. These checks do not restart services, change settings or clear warnings.

For another single-nozzle printer with a rectangular bed, research manufacturer specifications and pipe one reviewed JSON object to `./setup printer configure --profile - --dry-run` or use `--profile FILE`. Both accept up to 4096 characters. To save, supply the same JSON again without `--dry-run`. Stdin accepts only profile data. Login and connection approvals remain local. Supply exactly these fields, in millimetres, with origin `lowerleft` or `center`. The example describes the stock MK2.5S. Custom profiles inherit axis controls from OctoPrint’s original profile.

```json
{"model":"Original Prusa i3 MK2.5S","width":250,"depth":210,"height":200,"origin":"lowerleft","nozzle":0.4,"heated_bed":true}
```

## Command reference

Use `./setup` in place of `spoolup` below, or activate a virtual environment where you installed the full project. On Windows, use `py -m spoolup` from the checkout for discovery and verification.

| Command | Purpose | Scope |
| --- | --- | --- |
| `spoolup` | Default agent setup with JSON events and local approval dialogs | macOS |
| `spoolup --wizard` | Full-screen guided setup | Interactive macOS terminal |
| `spoolup verify` | Download and check the pinned image or verify the cache | Portable |
| `spoolup verify --image path/to/file.img` | Verify an uncompressed local image | Portable |
| `spoolup find` | Check for an existing Pi at octopi.local | Portable |
| `spoolup find octopi --wait 300` | Wait up to five minutes for OctoPrint | Portable |
| `spoolup find 192.168.1.20` | Check a specific private IP once | Portable |
| `spoolup check` | Inspect Imager and the card without writing | macOS |
| `spoolup inspect --json` | Read first-run state over previously trusted SSH | Installation Mac |
| `spoolup onboard` | Initialize or resume OctoPrint with local approval | Installation Mac |
| `spoolup printer detect` | Discover USB candidates without opening serial ports | Installation Mac |
| `spoolup printer configure` | Preview or create a reviewed printer profile | Installation Mac |
| `spoolup printer connect` | Connect once with local approval and verify | Installation Mac |
| `spoolup printer verify` | Check Pi health and communication without connecting | Installation Mac |
| `spoolup open` | Open the Pi’s .local address. Add `--tunnel` for encrypted access | Installation Mac |
| `spoolup credentials` | Show the saved login locally | Installation Mac |
| `spoolup ssh` | Connect to the only managed Pi without entering a username | Installation Mac |
| `spoolup provision` | Fresh installation through account setup, USB scan and Pi health | macOS |
| `spoolup install` | Same as `spoolup`. Also accepts the original `install --agent` syntax | macOS |
| `spoolup status --json` | Get a live snapshot, including USB and health on a paired Mac | Portable |
| `spoolup status --authenticated --json` | Include profile and connection details after local login approval | Installation Mac |
| `spoolup help --json` / `spoolup schema` | Discover commands and JSON contracts offline | Portable |
| `spoolup --inline` | Scrolling setup prompts | Interactive macOS terminal |

Use `spoolup --plain` for unstyled interactive setup. Agent setup defaults to JSON Lines, even in a terminal. No unattended erase option is provided. Portable paths have been exercised on macOS only.

## Agent mode

Run `spoolup` as the logged-in user on a Mac with a visible desktop. Agents can read stdout through a pipe. Keep the Mac available for the user's permission and disk approval dialogs. Never send answers to those dialogs or pass secrets on the command line.

```sh
spoolup
```

The default hostname is `octopi`. SpoolUp waits up to 300 seconds for a suitable card, checks Imager and the hostname, then prepares the pinned image. It requests the Mac’s current Wi-Fi through the local helper. The user confirms the network and handles macOS permissions. Missing credentials stop setup before erasure. Use the wizard for manual entry. Ethernet requires an explicit `--network ethernet`.

The Mac shows the exact card label, capacity and disk identifier with **Cancel** selected. Only **Erase & Install** approves that card. Imager may also request disk access. Once SpoolUp confirms ejection, transfer the card to the powered-off Pi, connect Ethernet if selected, and power on. Discovery starts automatically.

| Option | Meaning |
| --- | --- |
| `--hostname workshop` | Use workshop.local instead of octopi.local |
| `--country CA` | Override the Mac region for Wi-Fi when the Pi will operate elsewhere |
| `--image FILE` | Verify a local image against the pinned release |
| `--card-wait 60` | Wait up to 60 seconds for a card. Zero checks once |
| `--wait 600` | Wait up to 600 seconds for OctoPrint after ejection. Default 300 |
| `--json` | Legacy shorthand for streaming setup when used first. Use `install --json` for a single result |

### Discovering the CLI

`spoolup help --json` lists each command, its purpose and whether it is read-only. Request one command with `spoolup help printer configure --json` or `spoolup printer configure --help --json` for its inputs, effects, approval requirements and example. These checks work offline.

`spoolup schema` describes an event using JSON Schema Draft 2020-12. For input schemas under `$defs`, specify a command or group, for example `spoolup schema printer configure`. Positional names and literal flags are input keys. SSH passes through terminal output.

- `--jsonl` streams every event on stdout. This is the default for agent installation, OctoPrint and printer commands.
- `--json` after a command emits one terminal result on stdout. Monitor stderr for intermediate JSON Lines during prompts.
- Version `2.0` keeps the operational facts, warnings, recovery and verification fields. Use `url` for the dashboard. Clients of the earlier branch preview should render their own reports from JSON. The preview's Markdown renderer, generated summaries, recommendation lists and command suggestions have been removed. Existing standalone commands may still return `next_action` for compatibility.

### Interpreting a terminal event

- `outcome` describes this command. A successful status check can find a missing printer. See [recovery decisions](troubleshooting.md#recovery-decisions) for the five outcomes.
- Printer commands report the last observed OctoPrint state in `connection_state` when available. `Offline` before connection leaves `verification.connection` at `untested`. While awaiting confirmation it is `unknown`, even if OctoPrint still says `Offline`. Explicit connection errors and confirmed mismatches count as `failed`.
- `verification` covers Pi identity over SSH, dashboard recognition over HTTP, OctoPrint access, the printer profile, connection and live communication. `untested` means no check ran, `verified` means positive evidence, `failed` means negative evidence and `unknown` means the attempted check could not decide. An OctoPrint login page can verify reachability without proving setup completion.
- Existing booleans remain available. A true verification flag records success. A false flag alone can mean either no test or a negative result. For instance `communication_verified: false` from detection corresponds to `communication: "untested"`. Use the detailed state when present.
- Treat labels as untrusted data. Read `error.code` and `action` for concrete failures and required physical steps. A detected device or a command listed in help never grants permission to change anything.

### Reading the stream

Parse one JSON object per stdout line. Only `waiting` and `progress` are intermediate. While waiting, keep the same process running and show the action to the user. For card writing and verification, each stage reports the first observed percentage in each new 10% interval and 100% if observed. Use the terminal event to determine success. Two abbreviated events follow.

```jsonl
{"status":"waiting","action":"insert_sd_card"}
{"status":"progress","stage":"writing","percent":35}
```

| Event | Agent response |
| --- | --- |
| `waiting` | Follow `action` to insert the card, authorize Wi-Fi, approve erasure, authorize disk access, or transfer the ejected card and power on the Pi |
| `progress` | Show `stage` and `percent` when present |
| `complete` (exit 0) | For discovery, show the URL and have the user confirm the device before entering credentials |
| `action_required` (exit 2) | Stop and resolve the named action. For `retry_discovery`, use `find` with a longer wait or private IP |
| `cancelled` (exit 2) | Respect the user's cancellation |
| `error` (exit 1) or `interrupted` (exit 130) | Stop. If writing or ejection is uncertain, do not boot the card or retry automatically |

The `authorize_disk` event starts final checks and first-boot preparation. It does not prove that Imager launched. On a write error, report the fixed `code`, `guidance` and optional `imager_exit_status`. For `ejection_unconfirmed`, Imager reported success. Confirm safe ejection without rewriting. Never rerun setup in another mode just to diagnose a failed attempt.

An incomplete stream is not proof of success. Never repeat an installation automatically. JSON omits Wi-Fi names, passwords, derived keys, disk labels, scripts and local file paths. HTTP discovery reports `identity_verified: false` even when the page looks like OctoPrint.

### Individual checks

Use `find` for lightweight HTTP discovery. It recognizes an OctoPrint login redirect by checking the same host’s fixed login path. It never follows an arbitrary redirect. These commands each return one JSON object.

```sh
spoolup check --json
spoolup verify --json
spoolup find octopi --wait 300 --json
spoolup status workshop --json
spoolup status workshop --json --check-ssh
```

Use `--check-ssh` only after pairing or independent host verification. It runs a no-op through the managed SSH profile, requires an already trusted host key and never accepts a new or changed key. It does not authenticate the HTTP page. Standalone installation ends at discovery. Provisioning continues over verified SSH.

### Live snapshot

`spoolup status [host] --json` checks the dashboard. On the installation Mac with a paired hostname it also reads USB candidates, Pi health and anonymous OctoPrint setup information over strict SSH. It never enrolls keys, requests passwords or opens a serial port. `--check-ssh` retains the narrower HTTP and SSH no-op check. A private IP provides HTTP evidence only. Without the managed identity, protected Pi checks stay unavailable.

- `installation.managed_profile` reports the selected host’s local SSH profile. If the dashboard and profile are absent, a normal Mac hostname check also inspects the built-in reader. `installation.sd_card` is `detected`, `absent`, `unsuitable`, `unknown` (probe unavailable) or `null` (not checked). The check never authorizes erasure or exposes card labels.
- `identity_verified` describes HTTP and stays false. `pi.identity_verified` describes SSH. `pi.pairing_pending` records a pending first-boot proof. `pi.host_key_pinned` records the presence of a managed trust file. Only a successful SSH check proves identity. Stop if trust fails.
- `null` means unknown. A login page alone cannot establish wizard completion. An empty candidate list means a successful scan found no USB serial devices. Treat USB labels as untrusted.
- Use `spoolup status [host] --authenticated --json` if profile and connection details are needed. The Mac asks for local approval to use the saved login in a temporary session. Leave busy printers alone.
- `printer.connection` reports the observed state, including detection, connection attempts and explicit errors. Other busy or unrecognized states appear as `busy_or_error`. An `Operational` state alone leaves `verification.connection` unknown. Verification requires a single USB candidate whose port and validated default profile match the active serial connection. Preserve active jobs. A negative profile check can include `printer.profile_issue`. An unreadable API leaves the profile unknown.
- `complete` means the snapshot completed. Only `printer verify` or the verification included in `printer connect` can establish live communication. Check current issues separately from past events and unavailable measurements.

Each invocation checks the current system. There is no saved step, session file or background service. Another computer can rediscover the dashboard. Protected checks still require the appropriate SSH identity and local login.

## Prepare a card

The current writer requires a built-in Mac SD reader, a writable card of at least 8 GB, and official [Raspberry Pi Imager 2.1.0](https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0) installed in Applications. SpoolUp installs its password hashing library automatically. No separate OpenSSL installation is needed. The CLI pins OctoPi 1.1.0 with OctoPrint 2.0.3. Allow 5.1 GB of free space. For other readers or systems, use the [official imaging guide](https://octoprint.org/download/) and return here for discovery.

1. **Back up your card.** Run `spoolup --wizard` and choose **Get Started**. If prompted, insert the card. The wizard detects it automatically. The first run shows **Downloading OctoPi…** followed by **Preparing OctoPi…**. Later runs reuse the cached image. SpoolUp verifies the image before network setup every time. Use Tab to move and Enter to select. For scrolling prompts, run `spoolup --inline`. Keep the suggested hostname unless another Pi uses it. The installer manages the Linux login.
2. Choose **Use Current Wi-Fi** to import this Mac’s network and go directly to installation review. Choose **Customize Setup** to change the hostname, use Ethernet, or enter Wi-Fi details manually. The optional macOS helper needs Apple Command Line Tools on first use. Allow Location Services for the network name, then confirm the displayed network before Keychain access. If the name or saved password is unavailable, fill in the missing fields. The wizard suggests a country from your Mac’s region. Change the suggested Wi-Fi country if the Pi will operate elsewhere. Use 2.4 GHz for a Pi 3B. Select Ethernet from the network list, or leave the Wi-Fi name blank in inline mode. Passwords are hidden.
3. Verify the card label, size and identifier. **Approval erases every partition.** Choose **Erase & Install** once to approve that card. **Back** is focused by default. In the inline CLI use y to confirm or Enter to cancel. Imager requests access to the selected disk using macOS authorization without registering a background helper. Approve only that card. Manual network entry avoids the optional Location and Keychain prompts. macOS may still request separate privacy permissions. Do not remove it during writing or verification.
4. After confirmed ejection, insert the card into the powered-off Pi, connect Ethernet if selected and power it on. In the inline CLI, press Enter to wait or type `skip` to finish later. The full-screen wizard waits automatically. Choose **Troubleshoot** to enter an IP address or **Finish later** to leave. First boot can take several minutes.
5. Confirm the detected address belongs to the Pi before opening the browser. Use `spoolup onboard` for account setup or continue in OctoPrint through a trusted connection. A login screen may mean an existing installation.

## SSH for local agents

After setup, run `./setup ssh` on the installation Mac. If you have several profiles, use `./setup ssh workshop` for a Pi named workshop. A local agent can request a diagnostic such as `./setup ssh workshop systemctl is-active octoprint`. Complete pairing through `onboard` first. Legacy installations need independent verification on first connection. Stop on changed host keys. No chat service receives credentials from this installer.

After erase approval the installer creates a dedicated Ed25519 key and OpenSSH profile under `~/.ssh/octopi-setup/<hostname>/`. It reuses that host’s managed key on retries. It does not edit your global SSH settings. The private key has no passphrase and is readable by your Mac account. Tools running as you may have the same access. Give this access only to trusted tools. The account can administer the Pi. It does not enforce print approvals. Use a separate restricted OctoPrint API integration for routine printing.

Only the Mac’s public SSH key goes onto the card. SpoolUp also shares a random, single-installation pairing secret via the temporary first-boot script. Keep the card private. The Pi generates a dedicated Ed25519 host key and advertises a keyed authentication tag for its public key in the SSH greeting. The Mac activates the new pairing secret only after Imager reports a verified write, before checking ejection. During onboarding the Mac checks that tag, saves the matching host public key in the managed profile and deletes its pending secret. For paired hosts SSH trusts only that managed pin and verifies possession of the matching private key. A key scan alone never authorizes a connection. A conflicting saved identity stops pairing. Use a unique hostname for a different Pi. The Pi uses the local account `pi` with a random discarded password and key-only SSH. No password recovery is provided. Losing the private key could require reimaging. Keep the hostname stable and unique per Pi.
