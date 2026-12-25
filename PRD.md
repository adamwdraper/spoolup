# SpoolUp · CLI prototype

**Goal** — One conversation guides a maker from a blank card or a managed Pi to an authenticated OctoPrint installation and verified communication with an idle printer. Require no installed agent skill, plugin or Pi service beyond the existing OctoPi software. Users with an existing Pi can run `spoolup find` separately.

## Interface

- Check only the SD card after Get Started. If missing, watch for insertion automatically until a card appears or the user leaves the screen. Automatically prepare and verify OctoPi when a valid card appears. Show download progress only when needed and keep checksum checks within preparation. Show the destination at erase review. Skip Bonjour and system password tool checks. Install password hashing support with SpoolUp. Validate signed Imager before erase review and again at write time. Offer Enter to continue and keep separate check, verify, install and find subcommands. Offer the full-screen Textual wizard via `--wizard` on macOS. Offer scrolling Rich prompts via `--inline`. Keep plain output available without a graphical session. An agent can launch the same wizard.
- Share image validation and discovery across platforms. Separate hardware detection, authorization and imaging by operating system. Support physical writes on macOS first. Reject unsupported hosts before requesting credentials.
- Ask for network details only. Default the hostname and Wi-Fi region. Make Use Current Wi-Fi the primary action on macOS. Request access only on selection and advance to review on success. For the confirmed network, check the system Keychain first and use the user Keychain only on item-not-found. Stop on denial or cancellation. Offer Customize Setup below it for manual settings and Ethernet. Focus the missing field on import failure. Generate a per-host SSH identity on the installation Mac after approval. Keep the private key outside the repository and expose a local SSH command with no username or password prompts. Show the exact card and require one explicit Erase & Install action for every attempt with Back focused by default. Revalidate the media identity immediately before invoking signed Imager. Never bypass native protections.
- Confirm verification and ejection before transfer. Wait for the selected hostname or private IP. Offer browser handoff and retry without rewriting. The interactive installer may hand off at discovery. Agent setup continues with the separate onboarding command.

## Agent interface

- Default to agent setup for `spoolup` and `spoolup install` regardless of terminal attachment. Retain `install --agent` as a compatibility alias. Provide Wi-Fi import by default, explicit Ethernet, hostname and country overrides, and bounded card and discovery waits. Never read credentials or disk approval from stdin. Stop if Wi-Fi import fails.
- Emit JSON Lines on stdout. Separate waiting and progress from completion, cancellation, intervention and failure. Keep Wi-Fi names, credentials, card labels, local paths and scripts out of events. Provide single-object JSON for check, verify, find and status.
- Show local, exact-card approval with Cancel focused. Reuse image checks, signed Imager, media revalidation, deferred SSH provisioning, write verification and ejection. Never retry a write automatically. HTTP recognition does not authenticate a Pi. Optional SSH checks require a managed profile and a trusted host key.
- Distinguish pre-write checks, authorization errors, missing completion and unconfirmed ejection with fixed diagnostics. Never emit raw Imager output. Test redirected output, missing or changed media, denied permissions, cancellation, unknown write outcomes and delayed first boot. Verify native dialogs, Wi-Fi import, Ethernet, physical ejection and boot on hardware before release.

## OctoPrint onboarding

- Support both already-attached and unplugged printers. Use `inspect --json` with a managed, previously trusted SSH identity. Separate HTTP discovery from authenticated setup. Stop on changed identity, unexpected wizard requirements and unsupported versions.
- On the installation Mac use `onboard` to open a private forward to OctoPrint 2.0.3. Require native owner authentication, local account approval and acknowledgment of safety and community support notices. Save the generated or locally chosen administrator password in Keychain before account creation. Never emit it. Resume using the saved account without replacing an existing user.
- Enable online checks and plugin blocking and decline anonymous tracking for unanswered choices. Preserve previous choices. Leave camera settings and printer profiles unchanged. Defer updates and skip restore with user review. Verify administrator access, persisted preferences and first-run completion. Request logout. Do not issue persistent agent keys.
- Pair each new card via a fresh shared secret and an authenticated SSH host public key. Generate the host private key on the Pi. Preserve existing pairing state until Imager confirms a verified write. Publish the new secret before checking ejection. Paired SSH sessions must trust only the managed host key, excluding system-wide trust files. Require no fingerprint dialog on successful pairing. Stop on missing proof or changed trust. Preserve legacy profiles.
- Show the OctoPrint username `admin` during password selection and in the final onboarding event. Keep password display local via `credentials`. Default `open` to the Pi’s stable .local HTTP address on trusted networks and exit without a connection dialog. Offer encrypted browser access via `open --tunnel` until interrupted.
- Before release, exercise SSH rejection, first trust, Mac authentication and cancellation, Keychain persistence, interrupted account creation, changed credentials, mandatory plugins, browser access and reruns on a real installation. A completed wizard says nothing about USB communication or print readiness.

## Printer onboarding

- Use the four `printer` commands over verified SSH. Detect Linux USB serial candidates without opening ports. With ambiguous evidence ask for model, modifications or a photo. Never infer a specific upgrade from a USB bridge.
- Configure a reviewed single-nozzle rectangular profile from a stock MK2.5S preset or validated JSON. Support preview. Preserve original profiles, refuse conflicting defaults and read back saved settings. Keep secrets out of agent events.
- Require a local, cancel-first confirmation before a new serial connection. Check availability, device identity, profile and connection scripts again after approval. Never disrupt an active job, automatically reconnect, send G-code, change firmware or initiate a print.
- Verify the selected port, active profile, operational idle flags and fresh temperatures with inactive heater targets. Report recognized firmware when available. Physical calibration and first printing remain separate. Test swapped devices, cancellation, busy states, delayed readings, timeout, interrupted requests and real hardware before release.

- Include read-only Pi health in verification. Report active power, throttling and temperature flags separately from recorded events. Check CPU temperature, free space on the OctoPrint filesystem, service state and USB port stability. Keep missing readings explicit. Active issues require attention even if communication succeeds. Historical-only warnings should not block verification.

## Repeatable local testing

Provide a developer-only `./reset-test` preview with an explicit `--apply` and local approval. Scope credentials to the selected test hostname. Allow retaining the cached image. Test cancellation, repeated resets, changed trust records, unsafe paths and preservation of other profiles. Never invoke cleanup automatically during installation or recovery.

## Boundaries and release checks

Imager handles disk I/O. OctoPrint handles printer profiles, accounts and printing. No printer catalog, AI runtime or permanent custom Pi services.

Test the portable commands on macOS, Windows and Linux, including redirected output and missing dependencies. Before enabling each writer, test cancellation, media substitution, permissions, interrupted writes and recovery on that host. Verify two physical boots with Wi-Fi and Ethernet, key-only SSH and host verification, and check credential cleanup. Test discovery timeouts, unrelated web servers and hostname collisions.

[User guide](README.md)
