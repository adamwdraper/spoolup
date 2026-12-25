# Working on SpoolUp

## Helping a user

Start with `./setup status --json` on the user's network with local SD reader access. Use [onboarding](docs/onboarding.md) as needed. Ask only for unresolved intent, physical actions and approvals. A detected card or missing dashboard never authorizes erasure.

- For confirmed fresh setup use `./setup provision --jsonl` once. The launcher prepares dependencies. Keep the process running during local approvals. For a requested interactive wizard, launch `./setup --wizard` in a visible terminal.
- For existing or interrupted setups, inspect live state and use individual commands. Stop on changed identity or uncertain writes. Follow [troubleshooting](docs/troubleshooting.md). Never repeat a write or connection automatically.
- Keep credentials local. Never pipe approvals, bypass native protections, use raw disk writes or run the installer as root. Use only reviewed profile data with `--profile -`. Confirm hardware and idle safety before requesting a connection. Never start printing, heat or move axes.
- Report verified communication separately from physical print readiness. Leave the Pi dedicated to printer control.

## Developing SpoolUp

Read [README](README.md), [PRD](PRD.md) and the [development workflow](docs/development.md) before coding. Check repository root, branch, working tree and recent commits. Use a descriptive branch from current main for new tasks, or reuse an explicitly continued branch. Preserve uncommitted work. Never commit to main. Publish or merge only when requested.

Keep docs, schemas and tests current. Use a local virtual environment and synthetic fixtures. Never log secrets, personal paths or device dumps. Review staged changes for sensitive data. Report branch, tests and hardware gaps. See [agent evaluations](docs/agent-evaluations.md).

Only for an explicit fresh-user reset, follow [the reset procedure](docs/development.md#repeat-a-first-time-setup-test). Preview first, explain credential loss, ensure safe Pi shutdown and leave the Mac confirmation to the user. Never reset to fix a failed write or changed identity.
