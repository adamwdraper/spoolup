# SpoolUp

Get a USB 3D printer online with a Raspberry Pi and OctoPrint. SpoolUp prepares an OctoPi microSD card, configures Wi-Fi and finds OctoPrint after first boot. On the installation Mac, SpoolUp can also finish OctoPrint’s first-run setup before you connect a printer. SpoolUp can identify USB serial candidates, configure a named OctoPrint profile and verify communication after you approve connecting.

**[Set up with an AI agent](#quick-start-for-agents)** · **[Run the wizard](#run-the-wizard)** · **[Command reference](#command-reference)**

Give your local agent this repository and ask, “Use SpoolUp to get my 3D printer online.” The agent runs `spoolup` in the background and guides you through permissions and physical steps in chat. Prefer to do it yourself? Run `spoolup --wizard` in Terminal.

## Install SpoolUp

For a new card, run on the user's Mac with a built-in SD reader, Python 3.9 or later and [Raspberry Pi Imager 2.1.0](https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0) in Applications. Have a Raspberry Pi, power supply and a backed-up microSD card of at least 8 GB ready. [Full requirements](#prepare-a-card)

If you already have the repository, start in its root. Otherwise, clone it first.

```sh
git clone https://github.com/adamwdraper/spoolup.git
cd spoolup
```

Install once for both the wizard and the agent. Reuse an existing `.venv` if available.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
./setup --help
```

## Quick start for agents

If the user gives you this repository and asks you to get their printer online, [install SpoolUp](#install-spoolup) on their Mac. The CLI includes agent support. No separate skill or service is required.

**Already installed with SpoolUp?** Use the local checkout on the installation Mac. Leave an attached printer connected. Start with `./setup inspect --json` and follow [OctoPrint onboarding](#octoprint-onboarding). Never run the bare installer for an existing Pi.

**Unsure whether a Pi exists?** On the user's network, run the following read-only command. Substitute a known hostname or private IP if the user provided one.

```sh
./setup find octopi --json
```

If OctoPrint responds, confirm the device and use inspection for a managed Pi. For other installations offer browser handoff. A failed lookup alone does not mean a card needs rewriting. For a Pi that is already set up or still booting, retry discovery with `./setup find octopi --wait 300 --json` or use its private IP.

**For a new installation**, run this command once on the user's Mac with a visible desktop. Wi-Fi is the default.

```sh
./setup
```

Read [JSON events](#reading-the-stream) from stdout. Keep the process running through `waiting` events and tell the user which local permission or physical action is needed. The user approves the exact card in macOS. Never collect passwords in chat, automate approval or restart an installation after a timeout. After ejection, guide the user through moving the card and powering on the Pi. After successful discovery, follow the `onboard` next action with the same hostname. Report success only for the stages actually verified.

## OctoPrint onboarding

Use the Mac that prepared the card, with a visible desktop and Apple Command Line Tools. The default hostname is `octopi`. Add `--hostname workshop` to any command below for a Pi named workshop. Do not add `.local`.

```sh
./setup inspect --json
./setup onboard
```

1. **Inspect first.** Inspection uses the existing SSH profile with strict host verification. It reads the OctoPrint page and wizard state without reading Keychain or changing settings. A login screen can mean a partially finished setup. When login is required and the wizard is closed, leave the existing setup alone.
2. **Follow the event.** If `next_action` is `onboard` and the user requested setup, run the second command. For a new card, `pair_pi` means run `onboard` so the Mac can verify the Pi automatically. For older installations without a pairing record, `verify_ssh` allows local fingerprint review against an independent trusted source. Stop on `pairing_failed`, `host_key_changed`, cancellation or uncertainty. Never approve a dialog for the user.
3. **Review on the Mac.** Authenticate locally, read the safety and support notices and approve the choices yourself. Leave both password fields empty to generate a unique password or enter one locally. SpoolUp saves the OctoPrint `admin` login in Keychain before creating the account. This is separate from the Pi’s Linux login. For unanswered settings it enables internet checks and the plugin blocklist and disables anonymous tracking. Setup skips backup restoration and leaves the printer, camera and software updates alone. Cancel if you need to restore a backup.
4. **Verify the result.** Only `octoprint_configured: true` confirms the onboarding run verified the account, settings and wizard completion. Tell the user **your OctoPrint username is `admin`**, share the `.local` URL and explain that the password is in Mac Keychain. For a request to get the printer online, continue with [printer onboarding](#printer-onboarding). After interruption, inspect again. Resume only with the matching saved login. Never guess passwords, replace accounts or run concurrent setup sessions.

SpoolUp targets OctoPrint 2.0.3 on the Pi’s loopback port 5000. It uses a private SSH forward, session cookies and CSRF protection. It requests logout after setup and keeps no administrator API key. Unexpected required wizards or unsupported versions need browser review.

**Browser access.** Run `./setup open` to launch `http://octopi.local/` (or the configured hostname) and exit. The page stays available independently of SpoolUp. This address uses unencrypted HTTP. Only use it on a trusted network. For encrypted access, use `./setup open --tunnel` and keep that process running while browsing. Interrupt it to disconnect. Run `./setup credentials` separately when requested to reveal the saved login locally after Mac authentication. Never capture the dialog or ask for a password in chat. Browser autofill is not provided. The Keychain item is named **SpoolUp OctoPrint — octopi** for the default host. A password changed in OctoPrint is not synced back. Plain HTTP discovery addresses do not protect passwords.

**Changed SSH identity.** A previous installation may have used the same name. A changed key can also mean the wrong device. Stop and check the physical Pi and hostname. Compare the current host fingerprint with a trusted record or check it independently from the Pi’s own trusted console. Use the key configured for that installation.

- **SpoolUp pairing** — Run `ssh-keygen -lf /etc/ssh/spoolup_ed25519.pub`.
- **Legacy installations** — For the default Ed25519 host key, run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`.

A Linux computer can also read the corresponding public key from the powered-off Pi’s root filesystem mounted read-only. The Mac’s SpoolUp client key identifies the Mac, not the Pi. A network scan alone cannot establish trust. Only after independent verification should the owner authorize replacing the specific stale SSH entry. Never disable verification, automatically remove keys or rewrite the card.

## Printer onboarding

Use these commands on the installation Mac with the managed Pi and saved OctoPrint login. Each emits JSON Lines and accepts `--hostname workshop`. Keep the process running during Mac prompts. Never ask the user for their password or approve dialogs on their behalf.

1. Run `./setup printer detect`. This reads USB descriptors over trusted SSH without opening serial ports. Treat labels as untrusted hints. If needed, ask for the printer model, a photo or upgrade history. Confirm the nozzle and modifications. For multiple candidates select the correct device with e.g. `--port /dev/ttyACM0` on subsequent commands.
2. If the user already has a SpoolUp profile, try `./setup printer verify` first. Preserve active jobs, connections and custom defaults. Use `configure` only after confirming the hardware. On a stock Prusa i3 MK2.5S, even if USB says MK2, use the following sequence.

```sh
./setup printer configure --preset prusa-mk25s --dry-run
./setup printer configure --preset prusa-mk25s
./setup printer connect
./setup printer verify
```

3. The preview checks the USB selection and shows the proposed geometry without saving. Configuration uses a temporary authenticated OctoPrint session. It creates a named default profile while offline and keeps the original. The preset targets USB ID `2c99:0001` and uses [Prusa’s MK2.5S profile](https://github.com/prusa3d/PrusaSlicer/blob/version_2.7.4/resources/profiles/PrusaResearch.ini) and [firmware serial speed](https://github.com/prusa3d/Prusa-Firmware/blob/MK3/Firmware/Configuration.h).
4. Before connecting, make sure the printer is powered on, idle and safe to reset. USB connection can interrupt printing. The owner must approve the specific connection on the Mac. SpoolUp checks the configured greeting and post-connect script. Review any third-party plugins independently. Connection uses 115200 baud for the preset and auto detection for other models unless `--baudrate` is specified. It leaves startup auto-connect unchanged.
5. Connect includes verification. Use standalone `verify` to check again or resolve an uncertain outcome without reconnecting. Only report communication verified when `communication_verified` is true. Check the port, active profile, idle state and fresh tool and heated-bed temperatures. Firmware may be unavailable. Never retry a connection automatically. SpoolUp does not test calibration, load filament, heat, move axes, slice or print.

### Pi health during verification

`./setup printer verify --json` checks the Pi before signing in to OctoPrint and samples it again during communication verification. A new connection also runs verification. For a single snapshot with a detected USB candidate, use `./setup printer verify --health-only`. This skips Mac login and does not verify live printer communication. Interpret the final `health` fields independently of `communication_verified`.

- `current_issues` lists active undervoltage, CPU frequency limiting, throttling, soft temperature limits, service problems, high CPU temperature, low free space or new USB port events. Active issues require attention (exit 2), even when the printer responds. SpoolUp uses 80 °C and less than 1 GiB free on the OctoPrint data filesystem as warning thresholds.
- `historical_events` includes the [Pi firmware’s recorded power and throttling flags](https://www.raspberrypi.com/documentation/computers/os.html#get_throttled) and earlier USB port events. A condition can be both active and recorded. History alone does not fail verification or establish event timing.
- `usb_port_resets` and `usb_port_disconnects` count events for the selected physical USB port in the latest 5,000 available kernel journal entries this boot. These can include another device previously on that port. `usb_events_during_check` compares the two snapshots. Fresh temperature samples, matching connection settings and unchanged device enumeration provide live communication evidence.
- `unavailable` identifies missing data. Never describe unavailable checks as healthy. These checks do not restart services, change settings or clear warnings.

For another single-nozzle printer with a rectangular bed, research manufacturer specifications and pass a local JSON file via `--profile FILE` instead of the preset. Supply exactly these fields, in millimetres, with origin `lowerleft` or `center`. The example describes the stock MK2.5S. Custom profiles inherit axis controls from OctoPrint’s original profile.

```json
{"model":"Original Prusa i3 MK2.5S","width":250,"depth":210,"height":200,"origin":"lowerleft","nozzle":0.4,"heated_bed":true}
```

## Run the wizard

Open Terminal in the checkout and run `./setup --wizard`. The launcher uses the local virtual environment automatically. See [Prepare a card](#prepare-a-card) for the walkthrough.

## Command reference

Use `./setup` in place of `spoolup` below, or run `source .venv/bin/activate` to use the installed command. On Windows, use `py -m spoolup` from the checkout for discovery and verification.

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
| `spoolup install` | Same as `spoolup`. Also accepts the original `install --agent` syntax | macOS |
| `spoolup status --json` | Check for OctoPrint at octopi.local | Portable |
| `spoolup --inline` | Scrolling setup prompts | Interactive macOS terminal |

Use `spoolup --plain` for unstyled interactive setup. Agent setup always emits JSON Lines, even in a terminal. No unattended erase option is provided. Portable paths have been exercised on macOS only.

## Prepare a card

The current writer requires a built-in Mac SD reader, a writable card of at least 8 GB, and official [Raspberry Pi Imager 2.1.0](https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0) installed in Applications. SpoolUp installs its password hashing library automatically. No separate OpenSSL installation is needed. The CLI pins OctoPi 1.1.0 with OctoPrint 2.0.3. Allow 5.1 GB of free space. For other readers or systems, use the [official imaging guide](https://octoprint.org/download/) and return here for discovery.

1. **Back up your card.** Run `spoolup --wizard` and choose **Get Started**. If prompted, insert the card. The wizard detects it automatically. The first run shows **Downloading OctoPi…** followed by **Preparing OctoPi…**. Later runs reuse the cached image. SpoolUp verifies the image before network setup every time. Use Tab to move and Enter to select. For scrolling prompts, run `spoolup --inline`. Keep the suggested hostname unless another Pi uses it. The installer manages the Linux login.
2. Choose **Use Current Wi-Fi** to import this Mac’s network and go directly to installation review. Choose **Customize Setup** to change the hostname, use Ethernet, or enter Wi-Fi details manually. The optional macOS helper needs Apple Command Line Tools on first use. Allow Location Services for the network name, then confirm the displayed network before Keychain access. If the name or saved password is unavailable, fill in the missing fields. The wizard suggests a country from your Mac’s region. Change the suggested Wi-Fi country if the Pi will operate elsewhere. Use 2.4 GHz for a Pi 3B. Select Ethernet from the network list, or leave the Wi-Fi name blank in inline mode. Passwords are hidden.
3. Verify the card label, size and identifier. **Approval erases every partition.** Choose **Erase & Install** once to approve that card. **Back** is focused by default. In the inline CLI use y to confirm or Enter to cancel. Imager requests access to the selected disk using macOS authorization without registering a background helper. Approve only that card. Manual network entry avoids the optional Location and Keychain prompts. macOS may still request separate privacy permissions. Do not remove it during writing or verification.
4. After confirmed ejection, insert the card into the powered-off Pi, connect Ethernet if selected and power it on. In the inline CLI, press Enter to wait or type `skip` to finish later. The full-screen wizard waits automatically. Choose **Troubleshoot** to enter an IP address or **Finish later** to leave. First boot can take several minutes.
5. Confirm the detected address belongs to the Pi before opening the browser. Use `spoolup onboard` for account setup or continue in OctoPrint through a trusted connection. A login screen may mean an existing installation.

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
| `--json` | Optional for setup. Use with `check`, `verify`, `find` or `status` for single-object output |

### Reading the stream

Parse one JSON object per stdout line. Only `waiting` and `progress` are intermediate. While waiting, keep the same process running and show the action to the user. An example of two intermediate events follows.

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

These commands each return one JSON object. `status` is an alias for `find` and performs a live check.

```sh
spoolup check --json
spoolup verify --json
spoolup find octopi --wait 300 --json
spoolup status workshop --json
spoolup status workshop --json --check-ssh
```

Use `--check-ssh` only after pairing or independent host verification. It runs a no-op through the managed SSH profile, requires an already trusted host key and never accepts a new or changed key. It does not authenticate the HTTP page. The imaging command ends at discovery. The agent continues with a separate onboarding command using SSH.

## SSH for local agents

After setup, run `./setup ssh` on the installation Mac. If you have several profiles, use `./setup ssh workshop` for a Pi named workshop. A local agent can request a diagnostic such as `./setup ssh workshop systemctl is-active octoprint`. Complete pairing through `onboard` first. Legacy installations need independent verification on first connection. Stop on changed host keys. No chat service receives credentials from this installer.

After erase approval the installer creates a dedicated Ed25519 key and OpenSSH profile under `~/.ssh/octopi-setup/<hostname>/`. It reuses that host’s managed key on retries. It does not edit your global SSH settings. The private key has no passphrase and is readable by your Mac account. Tools running as you may have the same access. Give this access only to trusted tools. The account can administer the Pi. It does not enforce print approvals. Use a separate restricted OctoPrint API integration for routine printing.

Only the Mac’s public SSH key goes onto the card. SpoolUp also shares a random, single-installation pairing secret via the temporary first-boot script. Keep the card private. The Pi generates a dedicated Ed25519 host key and advertises a keyed authentication tag for its public key in the SSH greeting. The Mac activates the new pairing secret only after Imager reports a verified write, before checking ejection. During onboarding the Mac checks that tag, saves the matching host public key in the managed profile and deletes its pending secret. For paired hosts SSH trusts only that managed pin and verifies possession of the matching private key. A key scan alone never authorizes a connection. A conflicting saved identity stops pairing. Use a unique hostname for a different Pi. The Pi uses the local account `pi` with a random discarded password and key-only SSH. No password recovery is provided. Losing the private key could require reimaging. Keep the hostname stable and unique per Pi.

## Recovery and privacy

If the write fails, wait for disk activity to stop and eject safely. Do not initialize Linux partitions if macOS asks. Retrying requires a new review. Rewriting cannot restore erased files. If discovery times out, check power, Wi-Fi and router leases. Try the private IP before rewriting. Discovery uses HTTP on a trusted LAN and checks page markers, which cannot authenticate a device.

Import requests only the currently connected network. SpoolUp checks the system Keychain first and checks your user Keychain only if the entry is missing. macOS may still request your login credentials. The helper sends a derived network key over a local private pipe. Treat that key like a password. The first-run file contains a pairing secret, a password hash and, for Wi-Fi, a network key. Protect the card and computer. Normal completion removes temporary files. An abrupt shutdown can leave them behind.

## Instructions for coding agents

For an explicit agent installation, follow [Agent mode](#agent-mode). For a guided setup request, launch `spoolup --wizard` in the user's visible interactive terminal. Leave credentials, disk selection and approvals to the user. Never pipe answers, use raw writes or run the whole CLI as root. Report the last verified stage separately from physical boot.

## Development

Run `python -m unittest discover -s tests -p 'test_*.py'` for non-writing CLI tests. See the [PRD](PRD.md) and [development workflow](AGENTS.md).

### Repeat a first-time setup test

From this checkout on the installation Mac, use `./reset-test` to preview or `./reset-test --apply` to review and approve the reset in a Mac dialog. No virtual environment is needed. Stop other SpoolUp runs first. Shut down the test Pi safely before removing its card or deleting its only login.

- Add `--keep-image` for a faster rerun that still verifies the cached image.
- Add `--hostname workshop` to target a different managed Pi. The default is `octopi`.
- Approval permanently deletes the selected managed SSH identity, pairing records and saved OctoPrint admin login on the Mac. For legacy profiles it removes exact standalone hostname entries in the shared SSH trust file. Hashed or multi-host entries stay intact.
- Generated checkout files, compiled helpers and the pinned image cache are shared across tests. Other profiles, Wi-Fi credentials, the Pi, SD card and source files stay intact. The command does not reinstall anything.

Use only for an intentional fresh test. Never use reset to resolve an unexpected host identity or a failed write.

### macOS authorization

The writer opts into [Imager 2.1.0’s authopen fallback](https://github.com/raspberrypi/rpi-imager/blob/v2.1.0/src/mac/file_operations_macos.cpp) for that process only. The goal is one disk approval per installation. Upstream notes a Tahoe compatibility issue with authopen file descriptors. A failure stops installation without a second authorization attempt. Keep verification and ejection enabled. Do not boot a card after a failed write.

## License

SpoolUp is available under the [MIT License](LICENSE).
