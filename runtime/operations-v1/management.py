"""Office department operations using only the installed audited queue API."""

from copy import deepcopy
import hashlib
import json
import uuid
from pathlib import Path
import runpy

FOUNDERS = ("ai-first", "ai-second")
PREFIX = "Office30 "
ACTIONS = {
    "inspect": set(),
    "correct": {"block", "reason", "version"},
    "research": {"block", "reason"},
    "boundary": {"block", "reason"},
    "handoff": {"to", "reason"},
    "ack": {"event"},
}
director = runpy.run_path(str(Path(__file__).with_name("director.py")))


def _require(condition, error):
    if not condition:
        raise ValueError(error)


def _id(value):
    _require(isinstance(value, str) and str(uuid.UUID(value)) == value, "bad_id")
    return value


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(obj):
    return hashlib.sha256(_json(obj).encode()).hexdigest()


def _graph(get, root, project):
    ordered = {}
    visiting = set()

    def visit(key):
        if key in ordered:
            return
        _require(key not in visiting, "dependency_cycle")
        _require(len(ordered) + len(visiting) < 64, "graph_limit")
        visiting.add(key)
        job = get(_id(key))
        spec = job["spec"]
        _require(job["id"] == spec["id"] == key, "wrong_id")
        _require(job["project"] == spec["project"] == project, "wrong_project")
        deps = spec["depends"]
        _require(
            len(deps) == len(set(deps)) and deps == job["depends"], "bad_dependencies"
        )
        for dep in deps:
            visit(dep)
        visiting.remove(key)
        ordered[key] = job

    visit(root)
    return ordered


def _notice(job, event):
    """Only trust a pause by the actual owner, never user-supplied actor fields."""
    if not event or event["action"] != "pause" or event["actor"] != job["owner"]:
        return None
    text = event["feedback"]
    if not text.startswith(PREFIX):
        return None
    try:
        msg = json.loads(text[len(PREFIX) :])
    except (ValueError, RecursionError):
        return None
    if (
        not isinstance(msg, dict)
        or msg.get("root") != job["id"]
        or msg.get("project") != job["project"]
        or msg.get("to") not in FOUNDERS
        or msg.get("action") not in ("handoff", "research", "boundary")
    ):
        return None
    return dict(msg, event=event["seq"], sender=event["actor"])


def _inbox(db, call, user):
    rows = call(db, "list", {})["items"]
    items = []
    for row in rows:
        if row["code"] != "14-01":
            continue
        key = {"id": row["id"]}
        events = call(db, "history", key)["items"]
        for msg in _pending(row, events):
            if msg["to"] == user:
                items.append(msg)
    return dict(items=items, scanned=len(rows), possibly_truncated=len(rows) >= 200)


def _fix(nodes, p, staff):
    root, block = p["root"], p["block"]
    current = nodes[root]["spec"]["data"]
    version = p["version"]
    _require(
        type(current.get("version")) is int
        and type(version) is int
        and version == current["version"] + 1,
        "next_version_required",
    )
    _require(nodes[block]["spec"]["data"].get("office_block"), "not_a_block")
    leads = [
        j["spec"] for j in nodes.values() if j["spec"]["data"].get("office_blocks")
    ]
    _require(len(leads) == 1 and block in leads[0]["depends"], "missing_leader")
    lead = leads[0]
    _require(
        [r["id"] for r in lead["data"]["office_blocks"]] == lead["depends"],
        "bad_leader_links",
    )
    retained = current.get("office_retained", {})
    digest = _digest(
        dict(
            project=p["project"],
            root=root,
            block=block,
            reason=p["reason"],
            version=version,
        )
    )
    remap = {}
    reuse = {}
    jobs = []
    pause = []
    for key, job in nodes.items():
        spec = job["spec"]
        data = spec["data"]
        _require(job["owner"] == staff["USER"], "wrong_owner")
        _require(
            spec["revision"] == staff["REV"] and data.get("office_proof") is True,
            "unsupported_revision",
        )
        # Older plans have no stamp. A recorded stamp must still match the
        # active role before we reuse evidence or schedule a replacement.
        if "office_profile" in data:
            method = staff["methods"]["verify"](spec["code"], data)
            prepared = staff["prepare"](spec["code"], spec["revision"], method)
            _require(
                data["office_profile"] == prepared["profile_stamp"],
                "assignment_profile_changed",
            )
        _require(
            (
                data.get("version") == current["version"]
                and data.get("brief_sha256") == current.get("brief_sha256")
            )
            or retained.get(key) == _digest(spec),
            "mixed_version",
        )
        if key != block and not any(dep in remap for dep in spec["depends"]):
            _require(job["state"] == "accepted", "unresolved_input:" + key)
            reuse[key] = _digest(spec)
            continue
        _require(job["state"] != "running", "running_job:" + key)
        if job["state"] in ("queued", "review"):
            pause.append(key)
        new = deepcopy(spec)
        # Reserve the standard audit id so a different plan with the same version conflicts.
        tag = "audit" if key == root else "replace/" + key
        new["id"] = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL, f"office/plan/{p['project']}/{version}/{tag}"
            )
        )
        remap[key] = new["id"]
        new["depends"] = [remap.get(dep, dep) for dep in spec["depends"]]
        info = new["data"]
        info.update(
            version=version,
            change=p["reason"],
            brief_sha256=digest,
            office_replaces=key,
        )
        if key == block:
            info["office_correction"] = p["reason"]
            info["office_rule"] = (
                "Исправь указанный дефект только в пределах исходной задачи. Расширение верни постановщику."
            )
        if key == root:
            info["office_retained"] = reuse
        for row in info.get("office_blocks", []):
            row["id"] = remap.get(row["id"], row["id"])
        director["_budget"](new)
        jobs.append(new)
    _require(
        root in remap and not set(remap.values()).intersection(nodes),
        "invalid_replacement",
    )
    return dict(
        root=remap[root], replaced=remap, retained=list(reuse), jobs=jobs, pause=pause
    )


def _pending(job, events):
    pending = {}
    for event in events:
        msg = _notice(job, event)
        if msg:
            pending[msg["event"]] = msg
        elif event["action"] == "resume":
            for seq, msg in list(pending.items()):
                if (msg["action"] != "handoff" and event["actor"] in FOUNDERS) or (
                    event["actor"] == msg["to"]
                    and event["feedback"] == PREFIX + "ack " + str(seq)
                ):
                    del pending[seq]
    return list(pending.values())


def manage(db, call, staff, payload):
    user = staff["USER"]
    _require(user in FOUNDERS, "founder_only")
    if payload == {"action": "inbox"}:
        return _inbox(db, call, user)
    _require(isinstance(payload, dict), "invalid_request")
    p = payload.copy()
    apply = p.pop("apply", False)
    action = p.get("action")
    _require(
        type(apply) is bool
        and isinstance(action, str)
        and action in ACTIONS
        and set(p) == {"action", "project", "root"} | ACTIONS[action],
        "management_fields",
    )
    root = _id(p["root"])
    if "reason" in p:
        _require(director["_text"](p["reason"], 500), "invalid_reason")
    if "block" in p:
        _id(p["block"])
    key = {"id": root}

    def get(uid):
        return call(db, "get", {"id": uid})

    def history():
        return call(db, "history", key)["items"]

    with db.transaction():
        if apply and action != "inspect":
            # Same transaction lock as public.ops. Re-read all state after acquisition.
            db.execute("SELECT pg_advisory_xact_lock(7208,1)")
        nodes = _graph(get, root, p["project"])
        job = nodes[root]
        _require(
            job["spec"]["code"] == "14-01"
            and not job["spec"]["data"].get("office_block"),
            "audit_root_required",
        )
        events = history()
        pending = _pending(job, events)
        if action == "inspect":
            issues = [
                dict(
                    id=k,
                    state=j["state"],
                    returns=j["returns"],
                    waiting_for=[
                        d for d in j["depends"] if nodes[d]["state"] != "accepted"
                    ],
                )
                for k, j in nodes.items()
                if j["state"] != "accepted"
            ]
            return dict(
                root=root,
                owner=job["owner"],
                version=job["spec"]["data"].get("version"),
                pending=pending,
                open=issues,
                all_accepted=not issues,
            )
        if action == "ack":
            seq = p["event"]
            _require(type(seq) is int and seq > 0, "invalid_event")
            event = next((x for x in events if x["seq"] == seq), None)
            msg = _notice(job, event)
            _require(
                msg
                and msg["action"] == "handoff"
                and msg["to"] == user
                and user != job["owner"],
                "wrong_recipient",
            )
            if msg not in pending:
                return dict(event=seq, acknowledged=True, replay=True)
            _require(
                events[-1] == event
                and job["state"] == "paused"
                and job["feedback"] == event["feedback"],
                "stale_handoff",
            )
            if apply:
                call(db, "resume", dict(key, feedback=PREFIX + "ack " + str(seq)))
                _require(msg not in _pending(job, history()), "ack_failed")
            return dict(event=seq, acknowledged=apply, owner=job["owner"])
        _require(job["owner"] == user, "wrong_owner")
        if "block" in p:
            _require(
                p["block"] in nodes
                and nodes[p["block"]]["spec"]["data"].get("office_block"),
                "foreign_block",
            )
        if action == "correct":
            _require(
                not any(m["action"] == "handoff" for m in pending), "pending_handoff"
            )
            plan = _fix(nodes, p, staff)
            paused = [
                nodes[k] for k in plan["replaced"] if nodes[k]["state"] == "paused"
            ]
            if paused:
                # Never supersede a manual hold. A prior atomic correction must
                # already exist in full before an identical replay may succeed.
                _require(
                    not plan["pause"]
                    and all(
                        row["feedback"] == "Superseded by " + plan["root"]
                        for row in paused
                    ),
                    "resolve_pause_first",
                )
                for spec in plan["jobs"]:
                    existing = get(spec["id"])
                    _require(
                        existing["owner"] == user and existing["spec"] == spec,
                        "id_conflict",
                    )
                return dict(plan, applied=True, replay=True)
            if apply:
                for uid in plan["pause"]:
                    call(
                        db,
                        "pause",
                        dict(id=uid, feedback="Superseded by " + plan["root"]),
                    )
                    _require(get(uid)["state"] == "paused", "pause_failed")
                for spec in plan["jobs"]:
                    call(db, "submit", spec)
                    check = get(spec["id"])
                    _require(
                        check["owner"] == user and check["spec"] == spec, "id_conflict"
                    )
            return dict(plan, applied=apply)
        target = p.get("to", user)
        _require(
            target in FOUNDERS and (action != "handoff" or target != user),
            "invalid_recipient",
        )
        message = PREFIX + _json(dict(p, to=target, attempt=job["attempt"]))
        for event in events:
            if event["feedback"] == message and _notice(job, event):
                return dict(
                    event=event["seq"],
                    applied=True,
                    replay=True,
                    pending=_notice(job, event) in pending,
                )
        _require(not any(m["action"] == "handoff" for m in pending), "pending_handoff")
        _require(job["state"] in ("queued", "review"), "root_not_pausable")
        result = dict(applied=apply, to=target, root=root, action=action)
        if apply:
            call(db, "pause", dict(key, feedback=message))
            event = history()[-1]
            _require(
                get(root)["state"] == "paused"
                and event["feedback"] == message
                and _notice(job, event),
                "notice_failed",
            )
            result["event"] = event["seq"]
        return result
