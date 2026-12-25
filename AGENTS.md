# Working on SpoolUp

Read [README.md](README.md) for the user workflow and [PRD.md](PRD.md) for scope and release checks. Keep both current when behavior changes.

## Start a coding session

- Check `git rev-parse --show-toplevel`, `git status -sb` and recent commits. Work in the SpoolUp repository even when opened from a larger workspace.
- For a new task, create a descriptive branch such as `feature/network-setup` or `fix/card-validation` from current main before editing. For an explicitly continued task or PR, reuse its branch. A discussion alone needs no branch.
- Preserve uncommitted work. Use a separate worktree for unrelated changes when the checkout is busy. Never discard, stash or overwrite someone else's edits without permission.
- Never commit directly to main. Review staged paths and diffs before committing. Push, open a PR or merge only when requested. Approval to open a PR includes publishing its branch. It does not authorize merging.
- Report the branch, tests, outstanding risks and any hardware steps that remain unverified.

## Product and architecture

Help a maker get a Raspberry Pi online and verify OctoPrint communication with an idle printer in one conversation. For an existing managed Pi, start with `./setup inspect --json`, never the bare installer. Follow README onboarding guidance. Stop on changed host keys. Keep the Pi dedicated to printer control. OctoPrint owns accounts, printer profiles and print jobs. CAD, slicing, MCP servers and AI print orchestration belong in separate projects. Agents use the same documented CLI as people.

- `spoolup/__main__.py` dispatches commands, handles inline setup and prepares first boot. `wizard.py` owns the Textual screens. `ui.py` handles Rich and plain output.
- Default to Wi-Fi-first agent setup with JSON Lines and local macOS approval dialogs. Use `--wizard` for the full-screen macOS wizard. Keep the borderless wordmark responsive, support keyboard navigation and minimize typing. Preserve `--inline` and `--plain`. Keep `spoolup find` separate from onboarding. Keep automatic discovery after installation in both flows.
- `onboarding.py` coordinates first-run APIs and JSON guidance, `transport.py` handles SSH and HTTP sessions and `Account.m` owns local approvals and Keychain access. Never invoke the native helper directly.
- `printer.py` owns USB detection, approved profile selection, connection and verification. Follow README printer onboarding. Treat USB labels as untrusted and stop on ambiguous hardware or unknown connection outcomes.
- `portable.py` handles image preparation and discovery. `macos.py` validates the reader, card and signed Raspberry Pi Imager and runs the writer. Only the built-in macOS SD reader is currently supported for writing.
- `wifi.py` and `WiFi.m` handle optional, permission-based Wi-Fi import. Keep manual entry and Ethernet available. `access.py` manages per-host SSH identities. Preserve compatibility with existing keys under `~/.ssh/octopi-setup/<hostname>/`.

## Safety and privacy

- Launch interactive setup in a visible terminal when requested. Users enter secrets locally and approve each exact disk themselves. Never automate approval, pipe answers, run the whole installer as root or use raw disk writes.
- Keep Back focused on the erase screen. Preserve image checksum checks, media identity revalidation, native authorization, write verification and safe ejection. Stop on uncertain results. Never reflash automatically. Retry discovery or use a private IP when first boot takes time.
- Keep private keys on the installation computer. Never log or publish Wi-Fi details, derived keys, credentials, first-boot scripts, personal paths, screenshots with private data or device dumps. Use synthetic test fixtures. Check staged changes for secrets even when files are ignored.
- Treat SSH as administrative access. Discovery over HTTP alone cannot prove identity. Use only the documented onboarding command for requested account creation with native user approval. Never automate approvals, printer connections or physical printing.

## Development and verification

Use a repository-local virtual environment. From the repository root on macOS or Linux run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests
git diff --check
```

Reuse an existing environment when available. Run `./setup --wizard` for a visual preview and stop before disk approval. Test both standard and compact terminal sizes. Use Textual pilot tests and mocks for media writes, network access and credentials. Check that UI tests actually ran when Textual is optional. A mocked write does not establish that a real card boots.

## Reset SpoolUp for a fresh-user test

Only reset when the user explicitly requests a fresh test. Never use cleanup to troubleshoot a failed write or changed SSH identity.

- On the installation Mac, stop other SpoolUp runs and preview with `./reset-test`. Use `--hostname workshop` for a host other than `octopi` and `--keep-image` if the user wants to reuse the download. Use the same options when applying.
- Explain that reset removes shared test caches, the virtual environment and the selected Pi’s saved SSH identity, pairing records and OctoPrint login. Have the user shut down the Pi safely before deleting their only access.
- Run `./reset-test --apply` and leave the Mac confirmation to the user. Respect cancellation. Report the verified result and leave the checkout clean for the next test. The script leaves the Pi and SD card untouched. See [reset details](README.md#repeat-a-first-time-setup-test).
