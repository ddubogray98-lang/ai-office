"""Founder-facing operations. No worker control methods are exposed here."""

import json
from pathlib import Path
import runpy
import sys
import uuid


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate_field")
    return result


def _invalid_constant(_):
    raise ValueError("invalid_number")


def _input():
    raw = sys.stdin.read(262145)
    if len(raw.encode("utf-8")) > 262144:
        raise ValueError("request_too_large")
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
    if not isinstance(value, dict):
        raise ValueError("object_required")
    return value


def _get(db, call, staff, key):
    job = call(db, "get", key)
    spec = job["spec"]
    job["profile"] = staff["prepare"](spec["code"], spec["revision"])
    accepted = []
    for dep in spec["depends"]:
        previous = call(db, "get", {"id": dep})
        if previous["project"] != job["project"]:
            raise ValueError("wrong_project")
        if previous["state"] == "accepted":
            accepted.append(
                dict(
                    id=dep,
                    code=previous["spec"]["code"],
                    answer=previous["result"]["answer"],
                )
            )
    job["predecessors"] = accepted
    return job


def cli(db, args, call, staff):
    if len(args) == 1:
        cmd = args[0]
        if cmd in {"list", "report"}:
            return call(db, "stats" if cmd == "report" else "list", {})
        if cmd == "submit":
            spec = _input()
            staff["prepare"](spec.get("code"), spec.get("revision"))
            return call(db, "submit", spec)
        if cmd in {"plan", "start"}:
            plan = runpy.run_path(str(Path(__file__).with_name("director.py")))["plan"]
            jobs = plan(_input(), staff["titles"], staff["REV"])
            for spec in jobs:
                staff["prepare"](spec["code"], spec["revision"])
            if cmd == "plan":
                return jobs
            with db.transaction():
                return [call(db, "submit", spec) for spec in jobs]
    if len(args) == 2:
        cmd, ident = args
        key = {"id": str(uuid.UUID(ident))}
        if cmd == "history":
            return call(db, cmd, key)
        if cmd == "get":
            return _get(db, call, staff, key)
        if cmd in {"pause", "resume", "review"}:
            payload = _input()
            expected = {"feedback"}
            if cmd == "review":
                expected.update({"accept", "attempt"})
                if (
                    type(payload.get("accept")) is not bool
                    or type(payload.get("attempt")) is not int
                ):
                    raise ValueError("accept_and_attempt_required")
            if (
                set(payload) != expected
                or not isinstance(payload["feedback"], str)
                or not payload["feedback"].strip()
            ):
                raise ValueError("invalid_feedback_fields")
            return call(db, cmd, key | payload)
    raise ValueError("unsupported_command_or_arguments")
