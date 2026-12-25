"""Fresh-install handoff after verified ejection and first-boot discovery."""

from . import access, agent, health, onboarding, printer, report
from .transport import Intervention


def existing(host):
    # Any local record, including partial setup, needs inspection before a new write.
    try:
        access.directory(host).lstat()
    except FileNotFoundError:
        return False
    return True


def finish(host):
    """Never call the installer, configure a profile or open a serial port here."""
    try:
        if not (access.directory(host) / "pairing").is_file():
            return agent.required("pairing_failed", guidance="Card proof missing. Stop and review SSH trust.")
        result = onboarding.setup(host)
        if not result.get("octoprint_configured"):
            return agent.required("review_login", guidance=result["guidance"], identity_verified=True)
        report.changed("partial", **{k: v for k, v in result.items() if k not in ("next_action", "guidance")})
    except Intervention as exc:
        return agent.required(exc.args[0], guidance=exc.args[1])
    except KeyboardInterrupt:
        agent.emit("cancelled", guidance="Card ejected. Inspect the existing setup before continuing.")
        return 2
    except Exception:
        return agent.required("inspect_again", guidance="Check first-run state. Do not reflash or recreate the account.")

    agent.emit("progress", stage="detecting_printer")
    try:
        devices = printer.devices(host)
        candidates = [printer.candidate(d) for d in devices]
        report.changed("partial", candidates=candidates, communication_verified=False)
        snapshot = health.check(printer.remote, host, devices[0] if len(devices) == 1 else None)
    except Intervention as exc:
        return agent.required(exc.args[0], guidance=exc.args[1])
    except Exception:
        return agent.required("printer_detect", guidance="OctoPrint setup verified. Check USB and Pi health separately.")

    if snapshot["current_issues"]:
        return agent.required("review_pi_health", health=snapshot,
                              guidance="OctoPrint configured. Resolve current Pi issues before proceeding.")
    if not candidates:
        return agent.required("check_usb", health=snapshot,
                              guidance="OctoPrint configured. Check power and the USB data cable, then detect again.")
    agent.emit("complete", health=snapshot, guidance="Use HTTP only on a trusted network.")
    return 0
