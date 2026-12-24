# SpoolUp · CLI prototype

**Goal** — One terminal command guides a maker from a blank card to the OctoPrint wizard. Users with an existing Pi can go straight to discovery.

## Interface

- Check Imager, card identity, password tooling and Bonjour automatically. Run checks behind the welcome screen. Offer Get Started with an existing-installation shortcut and reusable check, verify, install and find subcommands. Use Textual for the seven interactive screens and Rich for line-mode summaries and progress. Keep plain output available without a graphical session. An agent can launch the same wizard.
- Share image validation and discovery across platforms. Separate hardware detection, authorization and imaging by operating system. Support physical writes on macOS first. Reject unsupported hosts before requesting credentials.
- Ask for network details only. Default the hostname and Wi-Fi region. Offer permission-based import of the current network on macOS and fall back to manual entry. Generate a per-host SSH identity on the installation Mac after approval. Keep the private key outside the repository and expose a local SSH command with no username or password prompts. Show the exact card and require one explicit Erase & Install action for every attempt with Back focused by default. Revalidate the media identity immediately before invoking signed Imager. Never bypass native protections.
- Confirm verification and ejection before transfer. Wait for the selected hostname or private IP. Offer browser handoff and retry without rewriting. Success means the user sees the wizard on the intended Pi.

## Boundaries and release checks

Imager handles disk I/O. OctoPrint handles printer profiles, accounts and printing. No printer catalog, AI runtime or permanent custom Pi services.

Test the portable commands on macOS, Windows and Linux, including redirected output and missing dependencies. Before enabling each writer, test cancellation, media substitution, permissions, interrupted writes and recovery on that host. Verify two physical boots with Wi-Fi and Ethernet, key-only SSH and host verification, and check credential cleanup. Test discovery timeouts, unrelated web servers and hostname collisions.

[User guide](README.md)
