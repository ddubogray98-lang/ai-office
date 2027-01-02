"""Office 12. Fixed checks of registered snapshots and project queue counts."""

import datetime as dt
import json
import runpy
import hashlib
from pathlib import Path


HERE = Path(__file__).resolve().parent
station = runpy.run_path(str(HERE / "stations14.py"))
allowed = station["allowed"]


def observe(db, project, code, name):
    if name not in allowed(project, code):
        raise PermissionError("role")
    if name != "queue":
        return station["observe"](project, code, name)
    if name == "queue":
        return dict(
            db.execute(
                "select state,count(*) from flow12.counts where project=%s group by state",
                (project,),
            ).fetchall()
        )


def verify_link(db, job):
    spec = job["spec"]
    m = spec["data"]["office_flow"]
    row = db.execute(
        "select project,steps,state,plan from flow12.runs where id=%s and owner=current_user",
        (m["run"],),
    ).fetchone()
    if not row or row[0] != spec["project"] or row[2] != "active":
        raise PermissionError("inactive")
    for stamp in (spec["due"], row[3]["until"]):
        if dt.datetime.fromisoformat(stamp) <= dt.datetime.now(dt.timezone.utc):
            raise PermissionError("expired")
    n = row[1][m["step"]]
    if (
        n["id"] != job["id"]
        or n["assignee"] != spec["code"]
        or n["state"] not in ("work", "research")
    ):
        raise PermissionError("detached")
    if set(spec["data"]) - {"office_flow", "office_profile", "office_proof", "facts"}:
        raise PermissionError("mixed")
    if job["project"] != spec["project"] or row[3]["project"] != spec["project"]:
        raise PermissionError("project")
    step = next(s for s in row[3]["steps"] if s["key"] == m["step"])
    research = n["state"] == "research"
    expected = step.get("research", "04-01") if research else step["code"]
    rights = allowed(spec["project"], expected)
    reads = step.get("read", [])
    if research:
        reads = [x for x in reads if x in rights]
    compute = None if research else step.get("compute")
    if (
        expected != spec["code"]
        or m["research"] is not research
        or m["read"] != reads
        or m["compute"] != compute
        or not rights
        or not set(reads) <= rights - station["LANG"]
        or (compute is not None and compute not in rights & station["LANG"])
    ):
        raise PermissionError("step_access")
    return m


def journal(db, j, name, result):
    m = j["spec"]["data"]["office_flow"]
    event = dict(
        event="station14",
        job=j["id"],
        attempt=j["attempt"],
        step=m["step"],
        project=j["project"],
        code=j["spec"]["code"],
        action=name,
        result_sha256=station["digest"](result),
        status="unavailable"
        if "unavailable" in result
        else "failed"
        if result.get("ok") is False
        or (
            name == "calculation"
            and not computation_ok(
                result, m["compute"] if j["project"] not in station["LEGACY"] else None
            )
        )
        else "observed",
    )
    for field in (
        "required",
        "executed",
        "origin",
        "revision",
        "captured",
        "sha256",
        "elapsed_ms",
        "language",
        "exit",
        "unavailable",
    ):
        if field in result:
            event[field] = result[field]
    db.execute(
        "insert into flow12.events(id,info) values(%s,%s::jsonb)",
        (m["run"], json.dumps(event)),
    )


def recheck(db, j, readings):
    verify_link(db, j)
    project = j["project"]
    code = j["spec"]["code"]
    if project not in station["LEGACY"] and "station14" in readings:
        current_required = station["registry"]()[project]["required"][code]
        if sorted(current_required) != readings["station14"]["required"]:
            raise PermissionError("requirements_changed")
    for name, value in readings.items():
        if "unavailable" in value or name in ("calculation", "station14"):
            continue
        if name not in allowed(project, code) - station["LANG"]:
            raise PermissionError("revoked")
        if project not in station["LEGACY"] and name != "queue":
            kind = station["ACTIONS"].get(name, name)
            current = station["registry"]()[project]["sources"][kind]
            station["fresh"](current["captured"], 86400)
            if value["sha256"] != current["sha256"]:
                raise PermissionError("changed")


async def workbench(db, j, source, ask):
    import asyncio

    m = verify_link(db, j)
    project = j["project"]
    code = j["spec"]["code"]
    readings = {}
    source["observed"] = readings

    async def read(name):
        verify_link(db, j)
        try:
            if project in station["LEGACY"] or name == "queue":
                value = observe(db, project, code, name)
            else:
                value = await asyncio.to_thread(observe, db, project, code, name)
        except Exception as exc:
            value = {"unavailable": type(exc).__name__}
        readings[name] = value
        journal(db, j, name, value)

    for name in dict.fromkeys(m["read"]):
        await read(name)
    # Public workers execute only fixed checks listed in the plan or required by the registry.
    required = station["registry"]()[project]["required"][code]
    for name in required:
        if name not in readings:
            await read(name)
    readings["station14"] = receipt14(j, readings, required)
    journal(db, j, "station14", readings["station14"])
    recheck(db, j, readings)
    return readings


def receipt14(job, values, required):
    spec = job["spec"]
    meta = spec["data"]["office_flow"]
    actions = sorted(
        k for k, v in values.items() if k in station["ACTIONS"] and v.get("ok") is True
    )
    complete = (
        set(required) <= set(actions)
        and set(meta["read"]) <= values.keys()
        and all(
            "unavailable" not in v and v.get("ok") is not False for v in values.values()
        )
    )
    if meta["compute"]:
        result = values.get("calculation", {})
        complete = complete and computation_ok(result, meta["compute"])
    return dict(
        ok=complete,
        required=sorted(required),
        executed=actions,
        sha256=station["digest"](
            [job["id"], job["attempt"], spec["project"], spec["code"], meta, values]
        ),
    )


def revalidate14(job, result):
    """Call before accepting a successful result, including after a founder wait."""
    spec = job.get("spec", {})
    project = spec.get("project", job.get("project"))
    if job.get("project", project) != project:
        raise PermissionError("project")
    values = dict(result.get("observed", {}))
    proof = values.pop("station14", None)
    managed = "office_flow" in spec.get("data", {})
    if project in station["LEGACY"] or (
        not managed and project not in station["registry"]()
    ):
        if proof is not None or set(values) & (
            set(station["ACTIONS"]) | set(station["ACTIONS"].values())
        ):
            raise PermissionError("foreign_station")
        return
    code = spec["code"]
    if dt.datetime.fromisoformat(spec["due"]) <= dt.datetime.now(dt.timezone.utc):
        raise PermissionError("expired")
    record = station["registry"]().get(project)
    if not record or code not in record["roles"] or job["project"] != project:
        raise PermissionError("station_revoked")
    required = record["required"][code]
    rights = allowed(project, code)
    if (
        not proof
        or proof.get("ok") is not True
        or proof != receipt14(job, values, required)
    ):
        raise PermissionError("coverage")
    meta = spec["data"]["office_flow"]
    if not set(meta["read"]) <= rights - station["LANG"]:
        raise PermissionError("read_revoked")
    if meta["compute"]:
        calc = values["calculation"]
        if (
            meta["compute"] not in rights & station["LANG"]
            or calc["language"] != meta["compute"]
            or not calc["program"].strip()
            or calc.get("sha256")
            != hashlib.sha256(calc["program"].encode()).hexdigest()
            or not computation_ok(calc, meta["compute"])
        ):
            raise PermissionError("compute")
    elif "calculation" in values:
        raise PermissionError("extra_compute")
    for name, value in values.items():
        if name == "calculation":
            continue
        if name not in rights - station["LANG"]:
            raise PermissionError("action_revoked")
        if name == "queue":
            continue
        actual = station["observe"](project, code, name)
        previous = dict(value)
        previous.pop("elapsed_ms")
        actual.pop("elapsed_ms")
        if actual["ok"] is not True or station["digest"](previous) != station["digest"](
            actual
        ):
            raise PermissionError("replay_mismatch")
    if dt.datetime.fromisoformat(spec["due"]) <= dt.datetime.now(dt.timezone.utc):
        raise PermissionError("expired")
    for action in set(values) & set(station["ACTIONS"]):
        station["fresh"](values[action]["captured"], 86400)
    if record != station["registry"]().get(project):
        raise PermissionError("registry_changed")


def computation_ok(result, required_language=None):
    """No executable model output in the public build."""
    return False
