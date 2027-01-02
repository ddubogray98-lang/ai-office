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
    job["profile"] = staff["prepare"](
        spec["code"],
        spec["revision"],
        staff["methods"]["verify"](spec["code"], spec["data"]),
    )
    job["profile_status"] = (
        "current_only"
        if "office_profile" not in spec["data"]
        else "matches"
        if spec["data"]["office_profile"] == job["profile"]["profile_stamp"]
        else "changed_since_assignment"
    )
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


def _ordinary(data):
    """Managed steps must follow their run's source checks and decision gates."""
    if "office_flow" in data:
        raise ValueError("managed_use_office_flow")


def _management_call(call):
    def checked(db, cmd, payload):
        if cmd == "submit":
            _ordinary(payload["data"])
        elif cmd in {"pause", "resume", "review"}:
            job = call(db, "get", {"id": payload["id"]})
            _ordinary(job["spec"]["data"])
        return call(db, cmd, payload)

    return checked


def cli(db, args, call, staff):
    if len(args) == 1:
        cmd = args[0]
        if cmd in {"list", "report"}:
            return call(db, "stats" if cmd == "report" else "list", {})
        if cmd in {"inbox", "manage"}:
            api = runpy.run_path(str(Path(__file__).with_name("management.py")))
            return api["manage"](
                db,
                _management_call(call),
                staff,
                {"action": "inbox"} if cmd == "inbox" else _input(),
            )
        if cmd == "reference":
            return runpy.run_path(str(Path(__file__).with_name("references.py")))[
                "lookup"
            ](_input())
        if cmd == "index":
            return runpy.run_path(str(Path(__file__).with_name("control.py")))["index"](
                _input()
            )
        if cmd == "submit":
            spec = _input()
            data = spec["data"]
            _ordinary(data)
            if "office_reference" in data:
                request = data["office_reference"]
                if not isinstance(request, dict) or set(request) != {
                    "id",
                    "file",
                    "query",
                }:
                    raise ValueError("invalid_reference_request")
                refs = runpy.run_path(str(Path(__file__).with_name("references.py")))
                resolved = refs["lookup"](dict(request, code=spec["code"]))
                if not resolved["matches"]:
                    raise ValueError("no_reference_match")
                evidence = data.setdefault("facts", [])
                if not isinstance(evidence, list) or not all(
                    isinstance(t, str) for t in evidence
                ):
                    raise ValueError("invalid_facts")
                match = resolved["matches"][0]
                evidence.append(
                    f"Справочный материал {resolved['file']}, {match['location']}, смещение {match['offset']}. {match['text']}"
                )
                data["office_reference_sha256"] = resolved["sha256"]
                data["office_proof"] = True
            if "office_method" in data:
                data.setdefault("office_proof", True)
                if data["office_proof"] is not True:
                    raise ValueError("proof_required")
            if type(data.get("office_proof", False)) is not bool:
                raise ValueError("invalid_office_proof")
            prepared = staff["prepare"](
                spec.get("code"),
                spec.get("revision"),
                staff["methods"]["verify"](spec["code"], spec["data"]),
            )
            if (
                data.setdefault("office_profile", prepared["profile_stamp"])
                != prepared["profile_stamp"]
            ):
                raise ValueError("assignment_profile_changed")
            return call(db, "submit", spec)
        if cmd in {"plan", "start"}:
            plan = runpy.run_path(str(Path(__file__).with_name("director.py")))["plan"]
            jobs = plan(_input(), staff["titles"], staff["REV"])
            for spec in jobs:
                prepared = staff["prepare"](
                    spec["code"],
                    spec["revision"],
                    staff["methods"]["verify"](spec["code"], spec["data"]),
                )
                spec["data"]["office_profile"] = prepared["profile_stamp"]
            if cmd == "plan":
                return jobs
            if jobs[0]["data"].get("office_proof") and not jobs[0]["data"]["facts"]:
                raise ValueError("provide_first_source_before_start")
            with db.transaction():
                return [call(db, "submit", spec) for spec in jobs]
    if len(args) == 2:
        cmd, ident = args
        key = {"id": str(uuid.UUID(ident))}
        if cmd == "trace":
            return runpy.run_path(str(Path(__file__).with_name("control.py")))[
                "inspect_job"
            ](db, call, key)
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
            if len(json.dumps(payload["feedback"], ensure_ascii=False)) > 5000:
                raise ValueError("shorten_feedback")
            if payload["feedback"].startswith(("Office30 ", "Superseded by ")):
                raise ValueError("reserved_feedback")
            if cmd == "resume":
                with db.transaction():
                    db.execute("SELECT pg_advisory_xact_lock(7208,1)")
                    job = call(db, "get", key)
                    _ordinary(job["spec"]["data"])
                    note = job.get("feedback") or ""
                    if note.startswith("Superseded by "):
                        raise ValueError("superseded_job")
                    if note.startswith("Office30 "):
                        history = call(db, "history", key)["items"]
                        api = runpy.run_path(
                            str(Path(__file__).with_name("management.py"))
                        )
                        if any(
                            m["action"] == "handoff"
                            for m in api["_pending"](job, history)
                        ):
                            raise ValueError("recipient_ack_required")
                    return call(db, cmd, key | payload)
            job = call(db, "get", key)
            _ordinary(job["spec"]["data"])
            if cmd == "review" and payload["accept"]:
                spec = job["spec"]
                if "office_profile" in spec["data"]:
                    name = staff["methods"]["verify"](spec["code"], spec["data"])
                    current = staff["prepare"](spec["code"], spec["revision"], name)
                    if current["profile_stamp"] != spec["data"]["office_profile"]:
                        raise ValueError("assignment_profile_changed")
                if type(job["spec"]["data"].get("office_proof", False)) is not bool:
                    raise ValueError("invalid_office_proof")
                if job["spec"]["data"].get("office_proof") is True:
                    marks = (job.get("result") or {}).get("marks")
                    if marks != ["ok"] * len(job["spec"]["checks"]):
                        raise ValueError("unresolved_evidence")
                    spec = job["spec"]
                    prior = []
                    for dep in spec["depends"]:
                        parent = call(db, "get", {"id": dep})
                        if (
                            parent["project"] != job["project"]
                            or parent["state"] != "accepted"
                        ):
                            raise ValueError("invalid_predecessor")
                        prior.append(dict(id=dep, answer=parent["result"]["answer"]))
                    control = runpy.run_path(
                        str(Path(__file__).with_name("control.py"))
                    )
                    if control["enforce"](
                        dict(
                            evidence=spec["data"],
                            checks=spec["checks"],
                            prior=prior,
                            answer=job["result"]["answer"],
                        )
                    ):
                        raise ValueError("unresolved_evidence")
            return call(db, cmd, key | payload)
    raise ValueError("unsupported_command_or_arguments")
