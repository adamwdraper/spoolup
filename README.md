# SpoolUp

A terminal wizard for preparing an OctoPi card and finding OctoPrint after first boot. No desktop app or AI agent is needed. Card writing is currently limited to Macs with a built-in SD reader.

## Start here

With Python 3.9 or later, install the development version in a virtual environment.

```sh
git clone https://github.com/adamwdraper/spoolup.git
cd spoolup
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
spoolup
```

On subsequent runs, use `./setup` from the checkout. On Windows, use `py -m spoolup` from the checkout for discovery and verification.

| Command | Purpose | Scope |
| --- | --- | --- |
| `spoolup` | Full-screen macOS wizard with automatic checks. | Interactive terminal |
| `spoolup verify` | Download and check the pinned image or verify the cache | Portable |
| `spoolup verify --image path/to/file.img` | Verify an uncompressed local image | Portable |
| `spoolup find` | Check for an existing Pi at octopi.local | Portable |
| `spoolup find octopi --wait 300` | Wait up to five minutes for OctoPrint | Portable |
| `spoolup find 192.168.1.20` | Check a specific private IP once | Portable |
| `spoolup check` | Inspect Imager and the card without writing | macOS |
| `spoolup ssh` | Connect to the only managed Pi without entering a username | Installation Mac |
| `spoolup install` | Configure, review, write and wait for the Pi | macOS |

Substitute `./setup` for `spoolup` when running from source. Use `--plain` before the subcommand for simple text. Redirected output is automatically plain. No unattended erase option is provided. Portable paths have been exercised on macOS only.

## Prepare a card

The current writer requires a built-in Mac SD reader, a writable card of at least 8 GB, and official [Raspberry Pi Imager 2.1.0](https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0) installed in Applications. SpoolUp installs its password hashing library automatically. No separate OpenSSL installation is needed. The CLI pins OctoPi 1.1.0 with OctoPrint 2.0.3. Allow 5.1 GB of free space. For other readers or systems, use the [official imaging guide](https://octoprint.org/download/) and return here for discovery.

1. **Back up your card.** Choose **Get Started**. If prompted, insert the card. The wizard detects it automatically. The first run shows **Downloading OctoPi…** followed by **Preparing OctoPi…**. Later runs reuse the cached image. SpoolUp verifies the image before network setup every time. Use Tab to move and Enter to select. For scrolling prompts, run `spoolup --inline`. Keep the suggested hostname unless another Pi uses it. The installer manages the Linux login.
2. Choose **Use Current Wi-Fi** to import this Mac’s network and go directly to installation review. Choose **Customize Setup** to change the hostname, use Ethernet, or enter Wi-Fi details manually. The optional macOS helper needs Apple Command Line Tools on first use. Allow Location Services for the network name, then confirm the displayed network before Keychain access. If the name or saved password is unavailable, fill in the missing fields. The wizard suggests a country from your Mac’s region. Change the suggested Wi-Fi country if the Pi will operate elsewhere. Use 2.4 GHz for a Pi 3B. Select Ethernet from the network list, or leave the Wi-Fi name blank in inline mode. Passwords are hidden.
3. Verify the card label, size and identifier. **Approval erases every partition.** Choose **Erase & Install** once to approve that card. **Back** is focused by default. In the inline CLI use y to confirm or Enter to cancel. Imager requests access to the selected disk using macOS authorization without registering a background helper. Approve only that card. Manual network entry avoids the optional Location and Keychain prompts. macOS may still request separate privacy permissions. Do not remove it during writing or verification.
4. After confirmed ejection, insert the card into the powered-off Pi, connect Ethernet if selected and power it on. In the inline CLI, press Enter to wait or type `skip` to finish later. The full-screen wizard waits automatically. Choose **Troubleshoot** to enter an IP address or **Finish later** to leave. First boot can take several minutes.
5. Confirm the detected address belongs to the Pi before opening the browser. The OctoPrint wizard handles web credentials and printer setup. A login screen may mean an existing installation.

## SSH for local agents

After setup, run `./setup ssh` on the installation Mac. If you have several profiles, use `./setup ssh workshop` for a Pi named workshop. A local agent can request a diagnostic such as `./setup ssh workshop systemctl is-active octoprint`. Verify the server fingerprint on the first connection. Stop on changed host keys. No chat service receives credentials from this installer.

After erase approval the installer creates a dedicated Ed25519 key and OpenSSH profile under `~/.ssh/octopi-setup/<hostname>/`. It reuses that host’s managed key on retries. It does not edit your global SSH settings. The private key has no passphrase and is readable by your Mac account. Tools running as you may have the same access. Give this access only to trusted tools. The account can administer the Pi. It does not enforce print approvals. Use a separate restricted OctoPrint API integration for routine printing.

Only the public key goes onto the card. The Pi uses the local account `pi` with a random discarded password and key-only SSH. No password recovery is provided. Losing the private key could require reimaging. Keep the hostname stable and unique per Pi.

## Recovery and privacy

If the write fails, wait for disk activity to stop and eject safely. Do not initialize Linux partitions if macOS asks. Retrying requires a new review. Rewriting cannot restore erased files. If discovery times out, check power, Wi-Fi and router leases. Try the private IP before rewriting. Discovery uses HTTP on a trusted LAN and checks page markers, which cannot authenticate a device.

Import requests only the currently connected network. SpoolUp checks the system Keychain first and checks your user Keychain only if the entry is missing. macOS may still request your login credentials. The helper sends a derived network key over a local private pipe. Treat that key like a password. The first-run file contains a network key and password hash. Protect the card and computer. Normal completion removes temporary files. An abrupt shutdown can leave them behind.

## Instructions for coding agents

For an explicit setup request, launch the wizard in the user's visible interactive terminal. Leave credentials, disk selection and approvals to the user. Never pipe answers, use raw writes or run the whole CLI as root. Report the last verified stage separately from physical boot.

## Development

Run `python -m unittest discover -s tests -p 'test_*.py'` for non-writing CLI tests. See the [PRD](PRD.md) and [development workflow](AGENTS.md).

### macOS authorization

The writer opts into [Imager 2.1.0’s authopen fallback](https://github.com/raspberrypi/rpi-imager/blob/v2.1.0/src/mac/file_operations_macos.cpp) for that process only. The goal is one disk approval per installation. Upstream notes a Tahoe compatibility issue with authopen file descriptors. A failure stops installation without a second authorization attempt. Keep verification and ejection enabled. Do not boot a card after a failed write.

## License

SpoolUp is available under the [MIT License](LICENSE).
