# Developing SpoolUp

Read the [PRD](../PRD.md) for scope and release checks. Use [agent evaluations](agent-evaluations.md) for conversational regressions.

## Start a coding session

- Check `git rev-parse --show-toplevel`, `git status -sb` and recent commits. Work in the SpoolUp repository even when opened from a larger workspace.
- For a new task, create a descriptive branch such as `feature/network-setup` or `fix/card-validation` from current main before editing. For an explicitly continued task or PR, reuse its branch. A discussion alone needs no branch.
- Preserve uncommitted work. Use a separate worktree for unrelated changes when the checkout is busy. Never discard, stash or overwrite someone else's edits without permission.
- Never commit directly to main. Review staged paths and diffs before committing. Push, open a PR or merge only when requested. Approval to open a PR includes publishing its branch. It does not authorize merging.
- Report the branch, tests, outstanding risks and any hardware steps that remain unverified.

## Product and architecture

Keep the Pi dedicated to printer control. OctoPrint owns accounts, profiles and jobs. CAD, slicing, MCP and AI orchestration are separate projects. Keep the CLI stateless. `report.py` carries evidence only during a single command. `provision.py` continues a verified installation using existing setup functions.

- `spoolup/__main__.py` dispatches commands, handles inline setup and prepares first boot. `wizard.py` owns the Textual screens. `ui.py` handles Rich and plain output.
- Use `./setup` directly for onboarding. It checks installation dependencies before approvals. After standalone installation, follow `onboard` directly. Reserve `inspect` for interrupted or uncertain setups. For custom profiles, use `--profile -` for reviewed JSON only. Never pipe credentials or approvals.
- Default to Wi-Fi-first agent setup with JSON Lines and local macOS approval dialogs. Use `--wizard` for the full-screen macOS wizard. Keep the borderless wordmark responsive, support keyboard navigation and minimize typing. Preserve `--inline` and `--plain`. Keep `spoolup find` separate from onboarding. Keep automatic discovery after installation in both flows.
- Keep the CLI stateless. `interface.py` describes commands, formats events and publishes schemas. `status.py` collects live evidence without pairing or changing settings. Use `--authenticated` only for requested profile and connection details. Agents interpret observations and choose commands. Only verification can establish printer communication.
- `onboarding.py` coordinates first-run APIs and JSON guidance, `transport.py` handles SSH and HTTP sessions and `Account.m` owns local approvals and Keychain access. Never invoke the native helper directly.
- `printer.py` owns USB detection, approved profile selection, connection and verification. Follow [printer onboarding](onboarding.md#printer-onboarding). Treat USB labels as untrusted and stop on ambiguous hardware or unknown connection outcomes.
- `portable.py` handles image preparation and discovery. `macos.py` validates the reader, card and signed Raspberry Pi Imager and runs the writer. Only the built-in macOS SD reader is currently supported for writing.
- `wifi.py` and `WiFi.m` handle optional, permission-based Wi-Fi import. Keep manual entry and Ethernet available. `access.py` manages per-host SSH identities. Preserve compatibility with existing keys under `~/.ssh/octopi-setup/<hostname>/`.

## Safety and privacy

- Launch interactive setup in a visible terminal when requested. Users enter secrets locally and approve each exact disk themselves. Never automate approval, pipe answers, run the whole installer as root or use raw disk writes.
- Keep Back focused on the erase screen. Preserve image checksum checks, media identity revalidation, native authorization, write verification and safe ejection. Stop on uncertain results. Never reflash automatically. Retry discovery or use a private IP when first boot takes time.
- Keep private keys on the installation computer. Never log or publish Wi-Fi details, derived keys, credentials, first-boot scripts, personal paths, screenshots with private data or device dumps. Use synthetic test fixtures. Check staged changes for secrets even when files are ignored.
- Treat SSH as administrative access. Discovery over HTTP alone cannot prove identity. Use only the documented onboarding commands for requested account creation with native user approval. Never automate approvals, printer connections or physical printing.

## Development and verification

Use a repository-local virtual environment. From the repository root on macOS or Linux run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests
git diff --check
```

Reuse an existing environment when available. Run `./setup --wizard` for a visual preview and stop before disk approval. Test both standard and compact terminal sizes. Use Textual pilot tests and mocks for media writes, network access and credentials. Check that UI tests actually ran when Textual is optional. A mocked write does not establish that a real card boots.

### Repeat a first-time setup test

From this checkout on the installation Mac, use `./reset-test` to preview or `./reset-test --apply` to review and approve the reset in a Mac dialog. No virtual environment is needed. Stop other SpoolUp runs first. Shut down the test Pi safely before removing its card or deleting its only login.

- Add `--keep-image` for a faster rerun that still verifies the cached image.
- Add `--hostname workshop` to target a different managed Pi. The default is `octopi`.
- Approval permanently deletes the selected managed SSH identity, pairing records and saved OctoPrint admin login on the Mac. For legacy profiles it removes exact standalone hostname entries in the shared SSH trust file. Hashed or multi-host entries stay intact.
- Generated checkout files, compiled helpers and the pinned image cache are shared across tests. Other profiles, Wi-Fi credentials, the Pi, SD card and source files stay intact. The command does not reinstall anything.

Use only for an intentional fresh test. Never use reset to resolve an unexpected host identity or a failed write.
