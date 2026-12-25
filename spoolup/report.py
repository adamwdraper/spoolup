"""Evidence for one CLI invocation. Never persisted or used to resume a workflow."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

# Public OctoPrint state strings only. Never return arbitrary server messages.
CONNECTING = ("Connecting", "Detecting", "Detecting serial connection")
CONNECTION_ERRORS = ("Error", "Offline after error")
CONNECTION_STATES = ("Offline", "Operational", "Unknown", "busy_or_error", *CONNECTING, *CONNECTION_ERRORS)

CHECKS = ("pi_identity", "dashboard", "octoprint", "printer_profile", "connection", "communication")
STATES = ("untested", "verified", "failed", "unknown")
OUTCOMES = ("not_started", "failed", "partial", "completed", "uncertain")
CURRENT = ContextVar("report", default=None)


@dataclass
class Report:
    approval_possible: bool = False
    outcome: str = "not_started"
    connection_state: str = ""
    checks: dict = field(default_factory=lambda: dict.fromkeys(CHECKS, "untested"))
    confirmed: dict = field(default_factory=dict)


@contextmanager
def invocation(approval_possible=False):
    token = CURRENT.set(Report(approval_possible=approval_possible))
    try:
        yield
    finally:
        CURRENT.reset(token)


def observe(**checks):
    if CURRENT.get():
        CURRENT.get().checks.update(checks)


def public_state(state):
    return state if state in CONNECTION_STATES else "busy_or_error"


def connection(state):
    """Track the last observation separately from verifying the selected connection."""
    current = CURRENT.get()
    if current:
        current.connection_state = public_state(state)
        if state in CONNECTION_ERRORS:
            observe(connection="failed")
        else:
            observe(connection="untested" if state == "Offline" else "unknown")


def changed(outcome, **confirmed):
    current = CURRENT.get()
    if current:
        current.outcome = outcome
        current.confirmed.update(confirmed)


@contextmanager
def mutation():
    """A missing response to a write cannot prove whether it took effect."""
    changed("uncertain")
    yield
    changed("partial")


def terminal(operation, status, code, fields):
    current = CURRENT.get() or Report()
    checks = current.checks.copy()
    if fields.get("ssh_verified") or fields.get("identity_verified") or (fields.get("pi") or {}).get("identity_verified"):
        checks["pi_identity"] = "verified"
    if code in ("host_key_changed", "pairing_failed"):
        checks["pi_identity"] = "failed"
    if fields.get("page"):
        checks["dashboard"] = "verified"
    if fields.get("octoprint_configured") or fields.get("login_required") or "first_run" in fields:
        checks["octoprint"] = "verified"
    if fields.get("profile_verified"):
        checks["printer_profile"] = "verified"
    if code == "check_temperatures":
        checks["communication"] = "failed"
    if fields.get("communication_verified"):
        checks.update(connection="verified", communication="verified")
    outcome = current.outcome
    if status == "complete":
        outcome = "completed"
    elif fields.get("communication_verified"):
        # Verification can succeed while an independent health issue blocks use.
        outcome = "partial"
    elif (outcome == "not_started" and operation in ("status", "find", "check", "inspect", "verify",
                                                      "printer.detect", "printer.verify")
          and fields.get("stage") != "arguments" and status != "cancelled"):
        outcome = "failed"
    result = dict(outcome=outcome, verification=checks)
    if current.connection_state:
        result["connection_state"] = current.connection_state
    if status != "complete":
        retry = (operation in ("find", "status") and code in ("retry_discovery", "discovery_failed")
                 and outcome == "failed" and not current.approval_possible)
        result["error"] = dict(code=code, outcome=outcome, retryable=retry,
                               human_action_required=not retry and code not in (
                                   "verify", "inspect_again", "invalid_arguments", "retry_discovery",
                                   "existing_installation"))
    return result
