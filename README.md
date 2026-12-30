# SpoolUp

```text
███████╗██████╗  ██████╗  ██████╗ ██╗     ██╗   ██╗██████╗
██╔════╝██╔══██╗██╔═══██╗██╔═══██╗██║     ██║   ██║██╔══██╗
███████╗██████╔╝██║   ██║██║   ██║██║     ██║   ██║██████╔╝
╚════██║██╔═══╝ ██║   ██║██║   ██║██║     ██║   ██║██╔═══╝
███████║██║     ╚██████╔╝╚██████╔╝███████╗╚██████╔╝██║
╚══════╝╚═╝      ╚═════╝  ╚═════╝ ╚══════╝ ╚═════╝ ╚═╝
```

SpoolUp connects your AI agent to a 3D printer through OctoPrint. Get a printer online, preview a slice, start the chosen revision and follow the print in chat.

## Install SpoolUp MCP

On your Mac, send this request to your local agent.

> Install SpoolUp MCP from https://github.com/adamwdraper/spoolup using your native MCP registration command. Verify the tools are available without connecting to a printer.

The agent installs the Python package and registers `spoolup-mcp` with your client. You don’t need to clone the repository or edit configuration files. If your client needs a restart, the agent should tell you.

**For agents** — Follow the [installation and verification steps](docs/mcp.md#install-with-the-current-harness) for the current harness. Installation ends at tool discovery. It does not authorize printer access or card setup.

## Print through conversation

Try “Check the printer at octopi without making changes” or “Help me get my 3D printer online.” Your agent handles model search and slicing. In MCP Apps clients, a live setup card shows download and SD card progress, Mac approval prompts and the handoff to the Pi. Model preview displays the STL. Print preview shows the sliced paths and settings. If you want to inspect the slice first, ask for a preview without uploading and choose **Prepare for printing** in that same card when ready. For a requested print, the agent prepares and uploads the slice. You press **Start print** in Preview. A separate Print card follows the observed job with controls, temperature charts and optional private snapshots. Only request a print when the printer and slice are ready. Starting a job can heat and move the printer.

See the [MCP guide](docs/mcp.md) for examples, compatibility, limitations and removal. For standalone setup, use the [CLI](#install-the-standalone-cli) or [wizard](#run-the-wizard).

## Install the standalone CLI

For a new card, run on the user's Mac with a built-in SD reader, Python 3.9 or later and [Raspberry Pi Imager 2.1.0](https://github.com/raspberrypi/rpi-imager/releases/tag/v2.1.0) in Applications. Have a Raspberry Pi, power supply and a backed-up microSD card of at least 8 GB ready. [Full requirements](docs/onboarding.md#prepare-a-card)

If you already have the repository, start in its root. Otherwise, clone it first.

```sh
git clone https://github.com/adamwdraper/spoolup.git
cd spoolup
```

Use the checkout launcher. The launcher tests password hashing before preparing an image, requesting Wi-Fi or asking for disk approval. If needed, it creates or reuses `.venv`, installs the pinned password hasher and restarts once. The wizard also prepares the UI dependencies. First use may require internet access. If `dependencies_unavailable` appears, resolve network or Python environment access before setup. No disk approval has been requested at that stage.

`./setup status --json`, `find`, `help` and `schema` work without installing packages. For the optional installed `spoolup` command, create a virtual environment and install the project with `python3 -m venv .venv` and `.venv/bin/python -m pip install .`.

## CLI quick start for agents

For CLI onboarding, start with `./setup status --json`. This reports live evidence about the dashboard, managed identity and available hardware. Authenticated status verifies a connection only when the serial port and active profile match a single detected printer. Keep attached printers connected. If the user’s intent is unclear, ask whether this is a new or existing setup.

For a confirmed fresh installation, back up the card and run `./setup provision --jsonl` once. **Approval erases the selected card.** The user handles local approvals, transfers the ejected card to the powered-off Pi and powers it on. SpoolUp pairs the Pi, sets up OctoPrint with local approval, checks USB and reports Pi health.

Confirm the printer model, modifications and nozzle before choosing a profile. A connection can reset the printer. Check that it is idle and safe before requesting local approval. SpoolUp sends one connection request, waits through serial detection and verifies communication without initiating a print, moving axes or heating components.

For existing installations or interruptions, follow [onboarding](docs/onboarding.md) and [troubleshooting](docs/troubleshooting.md). Never repeat provisioning automatically. Bare `./setup` retains the shorter installation through first-boot discovery.

## Run the wizard

Open Terminal in the checkout and run `./setup --wizard`. See [Prepare a card](docs/onboarding.md#prepare-a-card) for keyboard controls, manual network entry and Ethernet.

## Reference

- [Commands](docs/onboarding.md#command-reference) and [event contract](docs/onboarding.md#discovering-the-cli). Use `./setup help --json` for the catalog and `./setup help provision --json` for one command’s options and approvals.
- [SSH and pairing](docs/onboarding.md#ssh-for-local-agents), [recovery and privacy](docs/troubleshooting.md).
- [Product vision](VISION.md) and [next release · SpoolUp MCP](PRD-MCP.md).
- [Development](docs/development.md) and [agent evaluations](docs/agent-evaluations.md).

## License

SpoolUp is available under the [MIT License](LICENSE).
