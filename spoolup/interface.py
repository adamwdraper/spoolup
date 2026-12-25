"""Stateless CLI discovery, schemas and formatting. No hardware access."""

import argparse
import json
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import combinations

from . import report

SINK = ContextVar("event_sink", default=None)
VERSION = "2.0"
EVENTS = ("progress", "waiting", "complete", "action_required", "error", "cancelled", "interrupted")
OUTPUT = ContextVar("output", default=("arguments", "jsonl"))
# Prerequisites, effects, and local interactions. Never infer safety from a name.
TOOLS = {
    "status": ("network", "read", "Mac login only with --authenticated"),
    "find": ("network", "read", None),
    "check": ("Mac with SD reader", "read", None),
    "verify": ("image or internet", "image cache", None),
    "install": ("Mac, Imager and SD card", "erase card and provision Pi", "network, erase and disk approval"),
    "provision": ("confirmed fresh installation, Mac, Imager and SD card", "erase card, pair Pi and configure OctoPrint", "network, erase, disk and account approval"),
    "inspect": ("trusted SSH", "read", None),
    "onboard": ("managed Pi", "pair Pi and configure OctoPrint", "local setup approval"),
    "credentials": ("saved login", "show login locally", "Mac login"),
    "open": ("OctoPrint", "open browser", None),
    "ssh": ("managed Pi", "arbitrary administrative shell", "SSH trust if required"),
    "printer detect": ("trusted SSH", "read", None),
    "printer configure": ("USB and confirmed specifications", "save default profile unless --dry-run", "Mac login unless preview"),
    "printer connect": ("USB and verified profile", "connect once and verify", "Mac login and connection approval"),
    "printer verify": ("USB and trusted SSH", "read", "Mac login unless --health-only"),
}


@contextmanager
def output(operation, style, *, approval_possible=False):
    token = OUTPUT.set((operation, style))
    try:
        with report.invocation(approval_possible):
            yield
    finally:
        OUTPUT.reset(token)


def event(status, **fields):
    operation, style = OUTPUT.get()
    intermediate = status in ("progress", "waiting")
    if not intermediate and report.CURRENT.get():
        fields = {**report.CURRENT.get().confirmed, **fields}
    health = fields.get("health") or {}
    warnings = [{"kind": kind, "code": code}
                for kind in ("current_issues", "historical_events", "unavailable")
                for code in health.get(kind, [])]
    result = dict(schema_version=VERSION, operation=operation, status=status,
                  warnings=warnings, error=None, **fields)
    if not intermediate:
        code = fields.get("code") or fields.get("action") or status
        result.update(report.terminal(operation, status, code, fields))
    if SINK.get() is not None:
        return SINK.get()(result)
    stream = sys.stderr if style == "json" and intermediate else sys.stdout
    print(json.dumps(result, separators=(",", ":"), allow_nan=False), file=stream, flush=True)


def walk(parser, prefix=""):
    children = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
    if children is None:
        yield prefix, parser
    else:
        labels = {a.dest: a.help for a in children._choices_actions}
        for name, child in children.choices.items():
            child.description = labels.get(name)
            yield from walk(child, (prefix + " " + name).strip())


def formats(parser):
    for name, leaf in walk(parser):
        leaf.allow_abbrev = False
        if name in TOOLS and name != "ssh":
            group = leaf.add_mutually_exclusive_group()
            group.add_argument("--json", action="store_true", help="Single JSON result, progress on stderr")
            group.add_argument("--jsonl", action="store_true", help="Stream JSON Lines")
            leaf.add_argument("--schema", action="store_true", help="Describe inputs and events without running")


def describe(name, parser, *, detail=True):
    requirement, effect, approval = TOOLS[name]
    info = dict(name=name, description=parser.description, read_only=effect == "read")
    if not detail:
        return info
    properties = {}
    for arg in parser._actions:
        if arg.dest in ("help", "schema") or arg.help == argparse.SUPPRESS:
            continue
        key = arg.option_strings[0] if arg.option_strings else arg.dest
        kind = "boolean" if arg.nargs == 0 else "integer" if arg.type is int else "string"
        prop = {"type": kind}
        if arg.nargs == argparse.REMAINDER:
            prop = {"type": "array", "items": {"type": "string"}}
        if arg.help:
            prop["description"] = arg.help
        if arg.choices:
            prop["enum"] = list(arg.choices)
        if arg.default is not None:
            prop["default"] = arg.default
        if key in ("--card-wait", "--wait", "--baudrate"):
            prop["minimum"] = 0
        properties[key] = prop
    inputs = dict(type="object", properties=properties, additionalProperties=False)
    groups = []
    for group in parser._mutually_exclusive_groups:
        keys = [a.option_strings[0] for a in group._group_actions]
        if group.required:
            groups.append({"oneOf": [{"required": [key]} for key in keys]})
        else:
            for a, b in combinations(keys, 2):
                groups.append({"not": {"properties": {a: {"const": True}, b: {"const": True}},
                                       "required": [a, b]}})
    if name in ("install", "provision"):
        groups.append({"not": {"properties": {"--network": {"const": "ethernet"}},
                               "required": ["--network", "--country"]}})
    if groups:
        inputs["allOf"] = groups
    example = name.split()
    if name == "printer configure":
        example.extend(["--profile", "-", "--dry-run"])
    if name != "ssh":
        example.append("--jsonl" if approval else "--json")
    return dict(info, example=example, requires=requirement, effects=effect,
                local_interaction=approval, input=inputs,
                output="terminal" if name == "ssh" else "event")


def schema():
    string = {"type": "string"}
    props = dict(schema_version={"const": VERSION}, operation=string, status={"enum": list(EVENTS)},
                 warnings={"type": "array", "items": {"type": "object",
                 "required": ["kind", "code"], "properties": {"kind": string, "code": string}}},
                 error={"type": ["object", "null"], "properties": {"code": string}, "required": ["code"]})
    required = list(props)
    props.update(action=string, stage=string, guidance=string, percent={"type": "integer", "minimum": 0, "maximum": 100})
    outcome = {"enum": list(report.OUTCOMES)}
    boolean = {"type": "boolean"}
    props["error"]["properties"].update(outcome=outcome, retryable=boolean, human_action_required=boolean)
    props["error"]["required"] = list(props["error"]["properties"])
    props.update({key: boolean for key in (
        "card_ejected", "image_verified", "imager_verified", "ssh_verified", "profile_verified",
        "octoprint_configured", "operational", "idle", "changed", "created", "administrator_needed",
        "tracking_choice_needed", "login_required", "first_run", "encrypted", "tunnel_closed",
        "login_shown_locally")})
    props.update({key: string for key in (
        "hostname", "model", "port", "profile_id", "device", "username", "credentials", "printer_setup", "network")})
    props.update(connection_state={"enum": list(report.CONNECTION_STATES)},
                 page={"type": ["string", "null"]}, baudrate={"type": ["integer", "null"]},
                 size_bytes={"type": "integer"}, imager_exit_status={"type": "integer"},
                 preview={"type": "object"}, firmware={"type": ["object", "null"]},
                 temperatures_c={"type": "object"})
    props.update(outcome=outcome, verification={"type": "object", "required": list(report.CHECKS),
                 "properties": {k: {"enum": list(report.STATES)} for k in report.CHECKS}})
    optional_bool = {"type": ["boolean", "null"]}
    candidates = {"type": ["array", "null"], "items": {"type": "object", "properties": {
        "identification": {"type": "object", "properties": {
            "family": {"type": ["string", "null"]},
            "possible_models": {"type": "array", "items": string},
            "exact_model_verified": {"const": False}}}}}}
    props.update(
        candidates=candidates, nozzle_diameter_mm={"type": "number"}, heated_bed={"type": "boolean"},
        build_volume_mm={"type": "object", "required": ["width", "depth", "height"],
                         "properties": {k: {"type": "number"} for k in ("width", "depth", "height")}},
        url=string, code=string, next_action=string, identity_verified={"type": "boolean"},
        communication_verified={"type": "boolean"}, printing_tested={"type": "boolean"},
        installation={"type": "object", "properties": {
            "managed_profile": optional_bool,
            "sd_card": {"enum": ["detected", "absent", "unsuitable", "unknown", None]}}},
        pi={"type": "object", "properties": {"identity_verified": boolean, "pairing_pending": optional_bool,
                                             "host_key_pinned": optional_bool}},
        octoprint={"type": "object", "properties": {
            "first_run": optional_bool, "login_required": optional_bool,
            "authenticated": {"type": "boolean"}, "version": {"type": ["string", "null"]}}},
        printer={"type": "object", "properties": {
            "profile_verified": optional_bool, "connection_matches": optional_bool, "profile_issue": string,
            "candidates": candidates,
            "connection": {"enum": [*report.CONNECTION_STATES, None]},
            "communication_verified": {"const": False}}},
        health={"type": ["object", "null"], "properties": {
            key: {"type": "array", "items": string}
            for key in ("current_issues", "historical_events", "unavailable")}})
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object", "properties": props, "required": required,
            "if": {"properties": {"status": {"enum": ["waiting", "progress"]}}},
            "else": {"required": ["outcome", "verification"]},
            "allOf": [{"if": {"properties": {"status": {"enum": ["progress", "waiting", "complete"]}}},
                       "then": {"properties": {"error": {"type": "null"}}},
                       "else": {"properties": {"error": {"type": "object"}}}}]}


def discovery(parser, argv):
    """Handle metadata before parsing required arguments. Never consume a remote SSH command."""
    if argv[0] == "ssh" and len(argv) > 1 and argv[1] not in ("--help", "--json", "--schema"):
        return False
    standalone = argv[0] in ("help", "schema")
    want_schema = argv[0] == "schema" or "--schema" in argv
    if not standalone and not want_schema and not ("--help" in argv and "--json" in argv):
        return False
    names = [v for v in (argv[1:] if standalone else argv) if v not in ("--json", "--help", "--schema")]
    query = " ".join(names)
    found = [(n, p) for n, p in walk(parser) if n in TOOLS and
             (not query or n == query or n.startswith(query + " "))]
    if not found:
        parser.error("Unknown command")
    if argv[0] == "help" and "--json" not in argv and not want_schema:
        (found[0][1] if len(found) == 1 else parser).print_help()
        return True
    detailed = len(found) == 1
    if want_schema:
        doc = schema()
        if query:
            doc["$defs"] = {name.replace(" ", "."): describe(name, cmd)["input"] for name, cmd in found}
            if detailed and found[0][0] != "ssh":
                doc["properties"]["operation"] = {"const": found[0][0].replace(" ", ".")}
        doc["title"] = "SpoolUp event"
    else:
        doc = dict(schema_version=VERSION,
                   commands=[describe(name, cmd, detail=detailed) for name, cmd in found])
        if detailed:
            doc.update(formats=["--json", "--jsonl"] if found[0][0] != "ssh" else [],
                       intermediate=["waiting", "progress"],
                       exit_codes={"0": "complete", "1": "error", "2": "action required or cancelled",
                                   "130": "interrupted"} if found[0][0] != "ssh" else {})
        else:
            doc.update(start="status --json", details="help <command> --json", schema="schema <command>")
    print(json.dumps(doc, separators=(",", ":")))
    return True
