# Developing SpoolUp

Read the [MCP PRD](../PRD-MCP.md) for the next release and the [onboarding guide](onboarding.md) for existing behavior. Use [agent evaluations](agent-evaluations.md) for conversational regressions.

## Start a coding session

- Check `git rev-parse --show-toplevel`, `git status -sb` and recent commits. Work in the SpoolUp repository even when opened from a larger workspace.
- For a new task, create a descriptive branch such as `feature/network-setup` or `fix/card-validation` from current main before editing. For an explicitly continued task or PR, reuse its branch. A discussion alone needs no branch.
- Preserve uncommitted work. Use a separate worktree for unrelated changes when the checkout is busy. Never discard, stash or overwrite someone else's edits without permission.
- Never commit directly to main. Review staged paths and diffs before committing. Push, open a PR or merge only when requested. Approval to open a PR includes publishing its branch. It does not authorize merging.
- Report the branch, tests, outstanding risks and any hardware steps that remain unverified.

## Product and architecture

Keep the Pi dedicated to printer control. OctoPrint owns accounts, profiles and jobs. The [local MCP server](mcp.md) shares setup and transport code with the CLI. CAD, slicing and AI orchestration stay with external tools and the agent. Keep the CLI stateless. `report.py` carries evidence only during a single command. `provision.py` continues a verified installation using existing setup functions.

- `spoolup/__main__.py` dispatches commands and prepares first boot. `wizard.py` owns the Textual screens. `ui.py` handles Rich and plain output.
- Use `./setup` directly for onboarding. It checks installation dependencies before approvals. After standalone installation, follow `onboard` directly. Reserve `inspect` for interrupted or uncertain setups. For custom profiles, use `--profile -` for reviewed JSON only. Never pipe credentials or approvals.
- Default to Wi-Fi-first agent setup with JSON Lines and local macOS approval dialogs. Use `--wizard` for the full-screen macOS wizard. Keep the borderless wordmark responsive, support keyboard navigation and minimize typing. Keep `spoolup find` separate from onboarding. Keep automatic discovery after installation in both flows.
- Keep the CLI stateless. `interface.py` describes commands, formats events and publishes schemas. `status.py` collects live evidence without pairing or changing settings. Use `--authenticated` only for requested profile and connection details. Agents interpret observations and choose commands. Only verification can establish printer communication.
- `onboarding.py` coordinates first-run APIs and JSON guidance, `transport.py` handles SSH and HTTP sessions and `Account.m` owns local approvals and Keychain access. Never invoke the native helper directly.
- `printer.py` owns USB detection, approved profile selection, connection and verification. Follow [printer onboarding](onboarding.md#printer-onboarding). Treat USB labels as untrusted and stop on ambiguous hardware or unknown connection outcomes.
- `portable.py` handles image preparation and discovery. `macos.py` validates the reader, card and signed Raspberry Pi Imager and runs the writer. Only the built-in macOS SD reader is currently supported for writing.
- `wifi.py` and `WiFi.m` handle optional, permission-based Wi-Fi import. Keep manual entry and Ethernet available. `access.py` manages per-host SSH identities. Preserve compatibility with existing keys under `~/.ssh/octopi-setup/<hostname>/`.

## Safety and privacy

- Launch interactive setup in a visible terminal when requested. Users enter secrets locally and approve each exact disk themselves. Never automate approval, pipe answers, run the whole installer as root or use raw disk writes.
- Keep Back focused on the erase screen. Preserve image checksum checks, media identity revalidation, native authorization, write verification and safe ejection. Stop on uncertain results. Never reflash automatically. Retry discovery or use a private IP when first boot takes time.
- Keep private keys on the installation computer. Never log or publish Wi-Fi details, derived keys, credentials, first-boot scripts, personal paths, screenshots with private data or device dumps. Use synthetic test fixtures. Check staged changes for secrets even when files are ignored.
- Treat SSH as administrative access. Discovery over HTTP alone cannot prove identity. Use only the documented onboarding commands for requested account creation with native user approval. Never automate native approvals. Keep physical printing out of provisioning, onboarding and development tests. The [MCP PRD](../PRD-MCP.md) defines user-directed job control through MCP.

## Development and verification

Use a repository-local virtual environment. From the repository root on macOS or Linux run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests
git diff --check
```

Reuse an existing environment when available. Run `./setup --wizard` for a visual preview and stop before disk approval. Test both standard and compact terminal sizes. Use Textual pilot tests and mocks for media writes, network access and credentials. Check that UI tests actually ran when Textual is optional. A mocked write does not establish that a real card boots.

### MCP and Apps checks

Use Python 3.10+ and the checkout environment. Run the following from the repository root. Browser packages are test-only. The optional Node bundle exercises the published AppBridge against the same resources and synthetic tool handlers used in the tests.

```sh
.venv/bin/python -m pip install -e '.[mcp,test]' playwright
.venv/bin/python -m playwright install chromium --only-shell
mkdir -p .venv/bridge
(
  cd .venv/bridge
  npm install --prefix . --ignore-scripts --no-audit --no-fund @modelcontextprotocol/ext-apps@2.2.0 esbuild
  echo 'import {AppBridge,PostMessageTransport} from "@modelcontextprotocol/ext-apps/app-bridge";window.AppBridge=AppBridge;window.Transport=PostMessageTransport;' >host.js
  node_modules/.bin/esbuild host.js --bundle --outfile=bundle.js
)
.venv/bin/python -m unittest discover -s tests
git diff --check
```

All views and the gallery share the shadcn/ui Zinc theme. The host theme takes precedence over system appearance. Edit `ui/zinc.css`, then run `sh ui/build.sh` with Node and npm to regenerate the packaged `spoolup/mcp/ui.css`. The generated stylesheet is embedded in each resource. The installed MCP needs no Node runtime or remote styles.

Build the offline Apps gallery with `.venv/bin/python tests/gallery.py .venv/gallery.html` and open the generated HTML locally. The page runs the packaged views against synthetic responses in a sandbox. Replay resets the selected example. Print preview simulates approval, warm-up and completion in two stacked cards. Review before upload adds the in-place preparation step. Model preview has no transfer controls. No MCP connection is needed.

With Codex installed, run `.venv/bin/python tests/codex_smoke.py` before shipping MCP changes. The real Codex app server uses a temporary registration, reads all three views, previews a synthetic STL and calls `operation_status` with a synthetic ID in an ephemeral thread. This tests client-side protocol validation without a model turn or printer access.

Verify that no tests were skipped. The suite uses synthetic events over a Unix socket, concurrent publication in a temporary folder and mock printer calls. The CLI and wizard stay independent of MCP dependencies. The [compatibility table](mcp.md#compatibility-and-test-record) distinguishes the official Apps bridge from a desktop client.

For a registration smoke test, use an isolated home with temporary `CODEX_HOME` and `CLAUDE_CONFIG_DIR` directories. Follow the [native registration guide](mcp.md#install-with-the-current-harness). Check the absolute executable, inspect tools and resources, then unregister the test entry. Keep the user's real settings unchanged.

The stdio dispatcher lives in `spoolup/mcp/server.py`. Setup consumes structured events through a context-local sink. The runtime owns host sessions, operation handles and per-host lock files. The fixed SSH publisher stages only a validated slice. OctoPrint owns selection, printing, analysis and events. Only registered tools may be dispatched. Never add shell or arbitrary URL parameters to the agent interface.

### Setup release checks

Use the [onboarding guide](onboarding.md) as the reference for existing behavior. Record simulated checks separately from authorized hardware runs.

- Test portable discovery and image verification on macOS, Windows and Linux with redirected output, missing dependencies, timeouts, unrelated web servers and hostname collisions.
- Exercise cancellation, denied permissions, changed media, interrupted writes and unconfirmed ejection. Check that uncertain operations never replay automatically.
- On authorized test hardware, verify the Mac dialogs, signed Imager, physical ejection and two first boots, one on Wi-Fi and one on Ethernet. Check key-only SSH, first pairing, changed identity rejection and credential cleanup.
- Check Keychain persistence, cancelled authentication, interrupted account creation, changed credentials, unexpected wizard requirements, browser access and repeat onboarding.
- Verify USB changes, busy printers, delayed readings and connection timeouts with fixtures. On an authorized idle printer, verify the selected port, profile, fresh temperatures and Pi health without starting a print.

### Repeat a first-time setup test

From this checkout on the installation Mac, use `./reset-test` to preview or `./reset-test --apply` to review and approve the reset in a Mac dialog. No virtual environment is needed. Stop other SpoolUp runs first. Shut down the test Pi safely before removing its card or deleting its only login.

- The developer reset also unregisters `spoolup` through the Codex CLI and removes the dedicated MCP environment installed by the [GitHub instructions](mcp.md#install-from-github). This affects all Codex chats on the Mac. Restart Codex after the reset. Unexpected registration targets or environment layouts stop the reset. Other clients manage their own registrations.
- The saved OctoPi profile is what discovery reports as `installation.managed_profile` even when the Pi is unreachable. A preview alone leaves it in place. A reset cannot remove an actual dashboard on the network.
- Add `--keep-image` for a faster rerun that still verifies the cached image.
- Add `--hostname workshop` to target a different managed Pi. The default is `octopi`.
- Approval permanently deletes the selected managed SSH identity, pairing records and saved OctoPrint admin login on the Mac. For legacy profiles it removes exact standalone hostname entries in the shared SSH trust file. Hashed or multi-host entries stay intact.
- Generated checkout files, compiled helpers and the pinned image cache are shared across tests. Other profiles, Wi-Fi credentials, the Pi, SD card and source files stay intact. The command does not reinstall anything.

Use only for an intentional fresh test. Never use reset to resolve an unexpected host identity or a failed write.
