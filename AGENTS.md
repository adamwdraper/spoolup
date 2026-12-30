# Working on SpoolUp

## Installing MCP

For an MCP installation request, follow the [native registration guide](docs/mcp.md#install-with-the-current-harness). Use the current harness to register and verify the server. Stop at discovery. Do not run onboarding, access devices or edit client settings directly.

## Helping a user

Start onboarding with MCP `get_status` or `./setup status --json` on the user's network with local SD reader access. Use [onboarding](docs/onboarding.md) as needed. Ask only for unresolved intent, physical actions and approvals. A detected card or missing dashboard never authorizes erasure.

- For confirmed fresh setup use `./setup provision --jsonl` once. The launcher prepares dependencies. Keep the process running during local approvals. For a requested interactive wizard, launch `./setup --wizard` in a visible terminal.
- For existing or interrupted setups, inspect live state and use individual commands. Stop on changed identity or uncertain writes. Follow [troubleshooting](docs/troubleshooting.md). Never repeat a write or connection automatically.
- Keep credentials local. Never pipe approvals, bypass native protections, use raw disk writes or run the installer as root. Use only reviewed profile data with `--profile -`. Confirm hardware and idle safety before requesting a connection. Never start printing, heat or move axes during setup.
- Report verified communication separately from physical print readiness. Leave the Pi dedicated to printer control.

## Printing through MCP

Use the [MCP guide](docs/mcp.md). Select the managed host. Use `get_printer`, `get_job` and `list_files` for live evidence. Use `preview_model` for design review and `inspect_slice` for quiet checks. Preserve originals and distinguish supplied toolpaths from model geometry. Keep snapshots private and request them only when wanted.

For a requested print, `prepare_print` includes Preview and verification. For review before upload, set `preview_only` and let the maker advance that card. Use `operation_status` for receipt. Leave **Start print** to the maker in Preview. Never simulate the click or invoke `start_print` from chat. Use `get_job` for a quiet read and `show_print` for the live card. Bind controls to the current job ID. Never replay uncertain actions. Use `monitor_print` and matching terminal events for outcomes. Use host delivery if available and disclose when later notification is unavailable. Never claim completion from idle or 100% alone.

## Developing SpoolUp

Read [README](README.md), [vision](VISION.md), [MCP PRD](PRD-MCP.md) and the [development workflow](docs/development.md) before coding. Check repository root, branch, working tree and recent commits. Use a descriptive branch from current main for new tasks, or reuse an explicitly continued branch. Preserve uncommitted work. Never commit to main. Publish or merge only when requested.

Keep docs, schemas and tests current. Use a local virtual environment and synthetic fixtures. Never log secrets, personal paths or device dumps. Review staged changes for sensitive data. Report branch, tests and hardware gaps. See [agent evaluations](docs/agent-evaluations.md).

Only for an explicit fresh-user reset, follow [the reset procedure](docs/development.md#repeat-a-first-time-setup-test). Preview first, explain credential loss, ensure safe Pi shutdown and leave the Mac confirmation to the user. Never reset to fix a failed write or changed identity.
