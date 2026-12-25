# SpoolUp

```text
███████╗██████╗  ██████╗  ██████╗ ██╗     ██╗   ██╗██████╗
██╔════╝██╔══██╗██╔═══██╗██╔═══██╗██║     ██║   ██║██╔══██╗
███████╗██████╔╝██║   ██║██║   ██║██║     ██║   ██║██████╔╝
╚════██║██╔═══╝ ██║   ██║██║   ██║██║     ██║   ██║██╔═══╝
███████║██║     ╚██████╔╝╚██████╔╝███████╗╚██████╔╝██║
╚══════╝╚═╝      ╚═════╝  ╚═════╝ ╚══════╝ ╚═════╝ ╚═╝
```

Get a USB 3D printer online with a Raspberry Pi and OctoPrint. SpoolUp prepares an OctoPi microSD card, configures Wi-Fi and finds OctoPrint after first boot. On the installation Mac, SpoolUp can also finish OctoPrint’s first-run setup before you connect a printer. SpoolUp can identify USB serial candidates, configure a named OctoPrint profile and verify communication after you approve connecting.

**[Set up with an AI agent](#quick-start-for-agents)** · **[Run the wizard](#run-the-wizard)** · **[Command reference](docs/onboarding.md#command-reference)**

Give your local agent this repository and ask, “Use SpoolUp to get my 3D printer online.” The agent runs `spoolup` in the background and guides you through permissions and physical steps in chat. Prefer to do it yourself? Run `spoolup --wizard` in Terminal.

## Install SpoolUp

For a new card, run on the user's Mac with a built-in SD reader, Python 3.9 or later and [Raspberry Pi Imager 2.1.0](https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0) in Applications. Have a Raspberry Pi, power supply and a backed-up microSD card of at least 8 GB ready. [Full requirements](docs/onboarding.md#prepare-a-card)

If you already have the repository, start in its root. Otherwise, clone it first.

```sh
git clone https://github.com/adamwdraper/spoolup.git
cd spoolup
```

Use the checkout launcher. The launcher tests password hashing before preparing an image, requesting Wi-Fi or asking for disk approval. If needed, it creates or reuses `.venv`, installs the pinned password hasher and restarts once. Interactive setup also prepares the UI dependencies. First use may require internet access. If `dependencies_unavailable` appears, resolve network or Python environment access before setup. No disk approval has been requested at that stage.

`./setup status --json`, `find`, `help` and `schema` work without installing packages. For the optional installed `spoolup` command, create a virtual environment and install the project with `python3 -m venv .venv` and `.venv/bin/python -m pip install .`.

## Quick start for agents

Start every request with `./setup status --json`. This reports live evidence about the dashboard, managed identity and available hardware. Authenticated status verifies a connection only when the serial port and active profile match a single detected printer. Keep attached printers connected. If the user’s intent is unclear, ask whether this is a new or existing setup.

For a confirmed fresh installation, back up the card and run `./setup provision --jsonl` once. **Approval erases the selected card.** The user handles local approvals, transfers the ejected card to the powered-off Pi and powers it on. SpoolUp pairs the Pi, sets up OctoPrint with local approval, checks USB and reports Pi health.

Confirm the printer model, modifications and nozzle before choosing a profile. A connection can reset the printer. Check that it is idle and safe before requesting local approval. SpoolUp sends one connection request, waits through serial detection and verifies communication without initiating a print, moving axes or heating components.

For existing installations or interruptions, follow [onboarding](docs/onboarding.md) and [troubleshooting](docs/troubleshooting.md). Never repeat provisioning automatically. Bare `./setup` retains the shorter installation through first-boot discovery.

## Run the wizard

Open Terminal in the checkout and run `./setup --wizard`. See [Prepare a card](docs/onboarding.md#prepare-a-card) for keyboard controls, manual network entry and Ethernet.

## Reference

- [Commands](docs/onboarding.md#command-reference) and [event contract](docs/onboarding.md#discovering-the-cli). Use `./setup help --json` for the catalog and `./setup help provision --json` for one command’s options and approvals.
- [SSH and pairing](docs/onboarding.md#ssh-for-local-agents), [recovery and privacy](docs/troubleshooting.md).
- [Development](docs/development.md), [agent evaluations](docs/agent-evaluations.md) and [product requirements](PRD.md).

## License

SpoolUp is available under the [MIT License](LICENSE).
