"""Bounded project director. One transition transaction per run. No arbitrary production actions."""

import sys
import json
import uuid
import re
import runpy
import datetime as dt
from pathlib import Path
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parent
ops = runpy.run_path(str(ROOT / "ops.py"))
user = ops["USER"]
bench = runpy.run_path(str(ROOT / "bench12.py"))
titles = ops["staff"]["titles"]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def nonempty(s, n):
    return type(s) is str and 1 <= len(s.strip()) <= n


def deadline(value):
    # Keep the queue's input grammar, including fractional seconds and explicit offset.
    require(
        type(value) is str
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})",
            value,
        )
        and dt.datetime.fromisoformat(value).tzinfo is not None,
        "deadline",
    )
    return value


def current_sources(j):
    check = bench["revalidate14"]
    try:
        return check(j, j.get("result") or {}) is not False
    except Exception:
        return False


def validate(p):
    require(
        set(p) == {"project", "label", "goal", "basis", "until", "steps"}, "plan_fields"
    )
    require(
        re.fullmatch("[a-z0-9][a-z0-9_-]{0,62}", p["project"])
        and nonempty(p["label"], 100)
        and nonempty(p["goal"], 600)
        and nonempty(p["basis"], 600),
        "scope",
    )
    deadline(p["until"])
    steps = p["steps"]
    require(isinstance(steps, list) and 1 <= len(steps) <= 32, "steps")
    ids = set()
    for s in steps:
        require(
            set(s)
            <= {
                "key",
                "code",
                "task",
                "checks",
                "needs",
                "read",
                "facts",
                "gate",
                "after",
                "research",
                "proof",
            },
            "step_fields",
        )
        key = s["key"]
        require(
            re.fullmatch("[a-z][a-z0-9_-]{0,38}", key)
            and key not in ids
            and s["code"] in titles,
            "identity",
        )
        require(
            nonempty(s["task"], 1400)
            and type(s["checks"]) is list
            and 1 <= len(s["checks"]) <= 6
            and all(nonempty(x, 350) for x in s["checks"]),
            "instructions",
        )
        needs = s["needs"]
        require(
            type(needs) is list
            and len(set(needs)) == len(needs) <= 6
            and set(needs) <= ids,
            "ordered_dag",
        )
        ids.add(key)
        facts = s.get("facts", [])
        require(
            type(facts) is list
            and len(facts) <= 12
            and all(nonempty(x, 700) for x in facts),
            "facts",
        )
        require(s.get("gate", "internal") in ("internal", "founder"), "gate")
        if "after" in s:
            require(
                dt.datetime.fromisoformat(s["after"]).tzinfo is not None, "schedule"
            )
        reads = s.get("read", [])
        require(
            type(reads) is list
            and len(reads) <= 4
            and (set(reads) - {"python", "sql", "javascript"}) == set(reads)
            and set(reads) <= bench["allowed"](p["project"], s["code"]),
            "role_access",
        )
        if "research" in s:
            require(
                s["research"] in titles
                and bench["allowed"](p["project"], s["research"]),
                "researcher",
            )
        require(bench["allowed"](p["project"], s["code"]), "station_required")
        if "proof" in s:
            require(type(s["proof"]) is bool and facts, "proof")
    return p


def log(db, rid, **info):
    db.execute("insert into flow12.events(id,info) values(%s,%s)", (rid, Jsonb(info)))


def fetch(db, rid, lock=False):
    row = db.execute(
        "select owner,plan,steps,state from flow12.runs where id=%s"
        + (" for update" if lock else ""),
        (rid,),
    ).fetchone()
    require(row and (not lock or row[0] == user), "run_or_owner")
    return row


def save(db, rid, steps, state):
    db.execute(
        "update flow12.runs set steps=%s,state=%s,updated_at=clock_timestamp() where id=%s",
        (Jsonb(steps), state, rid),
    )


def create(db, p, managed=False):
    validate(p)
    if not managed:
        require(not p["label"].startswith("@13/"), "reserved_label")
        db.execute("select pg_advisory_xact_lock(7208,1)")
        require(
            not db.execute(
                "select 1 from flow12.runs where project=%s and label like '@13/book/%%' and state='active'",
                (p["project"],),
            ).fetchone(),
            "portfolio_active",
        )
    return persist(db, p)


def persist(db, p):
    rid = str(
        uuid.uuid5(uuid.NAMESPACE_URL, "office12:" + p["project"] + ":" + p["label"])
    )
    if db.execute(
        "insert into flow12.runs(id,project,label,plan) values(%s,%s,%s,%s) on conflict do nothing returning id",
        (rid, p["project"], p["label"], Jsonb(p)),
    ).fetchone():
        log(db, rid, event="start", basis=p["basis"], goal=p["goal"])
    owner, old, _, _ = fetch(db, rid)
    require(owner == user and old == p, "version_conflict")
    return rid


def job(db, jid):
    return ops["call"](db, "get", dict(id=jid))


def send(db, rid, p, s, allsteps, node, research=False):
    key = s["key"]
    code = s.get("research", "04-01") if research else s["code"]
    deps = [allsteps[k]["id"] for k in s["needs"]]
    if node.get("evidence") and not research:
        deps.append(node["evidence"])
    n = len(node.get("history", []))
    require(n < 6, "job_budget")
    jid = str(uuid.uuid5(uuid.UUID(str(rid)), key + ":" + str(n)))
    reads = s.get("read", [])
    task = s["task"]
    checks = s["checks"]
    facts = list(s.get("facts", []))
    if research:
        reads = [x for x in reads if x in bench["allowed"](p["project"], code)]
        task = (
            "Доразведка для "
            + task
            + " Разбери замечание по проверяемым фактам. Покажи найденное, что нельзя установить и альтернативу в пределах этапа. Не спрашивай основателя."
        )
        checks = [
            "Разбор замечания с границей достоверности и конкретным следующим действием."
        ]
    if node.get("reason"):
        facts.append(
            "Замечание проверяющего к предыдущей попытке: " + node["reason"][:900]
        )
    meta = dict(
        run=str(rid),
        step=key,
        research=research,
        read=reads,
        compute=None,
    )
    data = dict(
        facts=facts,
        office_flow=meta,
        office_profile=ops["staff"]["prepare"](code)["profile_stamp"],
    )
    if s.get("proof") and not research:
        data["office_proof"] = True
    spec = dict(
        id=jid,
        project=p["project"],
        code=code,
        revision=ops["staff"]["REV"],
        priority=50,
        depends=deps,
        depth=int(research),
        due=deadline(p["until"]),
        task=task,
        checks=checks,
        data=data,
    )
    ops["call"](db, "submit", spec)
    node.setdefault("history", []).append(jid)
    node.update(id=jid, state="research" if research else "work", assignee=code)
    log(db, rid, event=node["state"], step=key, job=jid, code=code, depends=deps)


def need_human(node, reason):
    node.update(state="attention", reason=reason[:1600])


def react(db, rid, p, s, steps, node):
    j = job(db, node["id"])
    state = j["state"]
    if state in ("queued", "running"):
        # Surface idle workers without retrying a live lease.
        elapsed = (
            dt.datetime.now(dt.timezone.utc)
            - dt.datetime.fromisoformat(j["updated_at"])
        ).total_seconds()
        if (
            elapsed > 1200
            and state == "queued"
            and not db.execute(
                "select 1 from flow12.counts where state='running' limit 1"
            ).fetchone()
        ):
            ops["call"](
                db,
                "pause",
                dict(
                    id=j["id"],
                    feedback="Office12: нет обработки 20 минут, проверь службу владельца",
                ),
            )
            need_human(
                node, "Проверь службу и авторизацию владельца. Задание приостановлено."
            )
            node["held"] = True
        elif elapsed > 1200 and state == "running" and not node.get("overdue"):
            node["overdue"] = True
            log(db, rid, event="overdue", job=j["id"])
        return
    if state in ("blocked", "paused"):
        need_human(node, "Пауза или лимит трёх попыток. " + j["feedback"][:1300])
        return
    extra = node["state"] == "research"
    r = j.get("result") or {}
    marks = r.get("marks") or []
    successful = state == "accepted" or (
        state == "review"
        and marks == ["ok"] * len(j["spec"]["checks"])
        and not r.get("blocked")
    )
    if successful and not current_sources(j):
        need_human(node, "Источники не прошли повторную проверку перед приёмкой")
        log(db, rid, event="source_rejected14", job=j["id"])
        return
    if state == "review":
        require(
            j["owner"] == user and j["spec"]["data"]["office_flow"]["run"] == str(rid),
            "scope_changed",
        )
        if not marks or r.get("blocked") or len(marks) != len(j["spec"]["checks"]):
            need_human(node, "Требуется разбиение или повторная проверка")
            return
        why = str(r["reason"])[:1300]
        if "clarify" in marks and not extra and not node.get("evidence"):
            node["reason"] = why
            if not bench["allowed"](p["project"], s.get("research", "04-01")):
                need_human(node, "No registered research role for this project")
                return
            ops["call"](
                db,
                "pause",
                dict(
                    id=j["id"],
                    feedback="Office12: заменено после запроса сведений. " + why,
                ),
            )
            send(db, rid, p, s, steps, node, True)
            return
        ok = all(x == "ok" for x in marks)
        if ok and s.get("gate") == "founder" and not extra:
            node.update(
                state="decision",
                reason="Нужно решение основателя по согласованной границе: "
                + s["task"],
            )
            return
        if not ok and "redo" not in marks and j["attempt"] >= 2:
            need_human(node, "Источников недостаточно после перепроверки. " + why)
            return
        state = ops["call"](
            db,
            "review",
            dict(
                id=j["id"], attempt=j["attempt"], accept=ok, feedback="Office12. " + why
            ),
        )["state"]
        log(db, rid, event=state, job=j["id"], marks=marks)
        if state == "blocked":
            need_human(node, why)
    if state == "accepted":
        if extra:
            node["evidence"] = node["id"]
            send(db, rid, p, s, steps, node)
        else:
            node.update(state="done", reason="Проверено")


def advance(db, rid):
    _, p, steps, status = fetch(db, rid, True)
    if status != "active":
        return
    old = json.dumps(steps, sort_keys=True)
    now = dt.datetime.now(dt.timezone.utc)
    for s in p["steps"]:
        node = steps.setdefault(s["key"], dict(state="waiting", assignee=s["code"]))
        if node["state"] in ("work", "research"):
            react(db, rid, p, s, steps, node)
        if node["state"] == "waiting" and all(
            steps[k]["state"] == "done" for k in s["needs"]
        ):
            if "after" in s and dt.datetime.fromisoformat(s["after"]) > now:
                node["scheduled"] = s["after"]
                continue
            if dt.datetime.fromisoformat(p["until"]) < now:
                need_human(node, "Срок плана истёк до запуска этапа")
            else:
                send(db, rid, p, s, steps, node)
    states = {n["state"] for n in steps.values()}
    if states == {"done"}:
        status = "complete"
    elif states.isdisjoint({"work", "research"}) and not any(
        n.get("scheduled") and n["state"] == "waiting" for n in steps.values()
    ):
        status = "decision" if "decision" in states else "attention"
    if old != json.dumps(steps, sort_keys=True) or status != "active":
        save(db, rid, steps, status)
        log(
            db,
            rid,
            event="transition",
            state=status,
            steps={k: n["state"] for k, n in steps.items()},
        )
        print(rid, status, flush=True)


def tick(db):
    ids = db.execute(
        "select id from flow12.runs where owner=current_user and state='active' and label not like '@13/%' order by updated_at"
    ).fetchall()
    for (rid,) in ids:
        try:
            with db.transaction():
                db.execute("select pg_advisory_xact_lock(7208,1)")
                advance(db, str(rid))
        except Exception as exc:
            with db.transaction():
                _, _, st, status = fetch(db, rid, True)
                if status == "active":
                    log(db, rid, event="error", reason=type(exc).__name__)
                    save(db, rid, st, "attention")
                    log(db, rid, event="transition", state="attention")
            print("attention", rid, type(exc).__name__, flush=True)
    return len(ids) + portfolio(db, "cycle")


def portfolio(db, cmd, payload=None):
    module = runpy.run_path(str(ROOT / "portfolio13.py"))
    with db.transaction():
        db.execute("select pg_advisory_xact_lock(7208,1)")
        return module["Director"](db, globals()).command(cmd, payload)


def action(db, rid, op, payload):
    db.execute("select pg_advisory_xact_lock(7208,1)")
    _, p, steps, state = fetch(db, rid, True)
    require(not p["label"].startswith("@13/"), "portfolio_controlled")
    why = payload["reason"]
    require(nonempty(why, 900), "reason")
    if op == "pause":
        require(state in ("active", "attention", "decision"), "pause")
        for n in steps.values():
            if n["state"] in ("work", "research") and job(db, n["id"])["state"] in (
                "queued",
                "running",
                "review",
            ):
                ops["call"](
                    db, "pause", dict(id=n["id"], feedback="Office12 pause " + why)
                )
                n["held"] = True
        state = "paused"
    elif op == "resume":
        require(state in ("paused", "attention"), "resume")
        for n in steps.values():
            if n.pop("held", False):
                ops["call"](
                    db, "resume", dict(id=n["id"], feedback="Office12 resume " + why)
                )
                n["state"] = (
                    "research"
                    if job(db, n["id"])["spec"]["data"]["office_flow"]["research"]
                    else "work"
                )
        state = "active"
    elif op in ("decide", "supplement"):
        require(state not in ("paused", "complete"), "state")
        key = payload["step"]
        n = steps[key]
        s = next(x for x in p["steps"] if x["key"] == key)
        if op == "decide":
            require(
                n["state"] == "decision"
                and payload["job"] == n["id"]
                and type(payload["accept"]) is bool,
                "stale",
            )
            j = job(db, n["id"])
            require(
                j["state"] == "review" and j["attempt"] == payload["attempt"], "attempt"
            )
            if payload["accept"]:
                require(current_sources(j), "stale_sources14")
            ops["call"](
                db,
                "review",
                dict(
                    id=j["id"],
                    attempt=j["attempt"],
                    accept=payload["accept"],
                    feedback=why,
                ),
            )
            n.update(state="work")
        else:
            require(n["state"] == "attention" and "id" in n, "supplement")
            if job(db, n["id"])["state"] == "review":
                ops["call"](
                    db,
                    "pause",
                    dict(id=n["id"], feedback="Office12: новые сведения. " + why),
                )
            n["reason"] = why
            send(db, rid, p, s, steps, n)
        state = "active"
    else:
        raise ValueError("action")
    save(db, rid, steps, state)
    log(db, rid, event=op, details=payload)
    return state


def show(db, rid):
    owner, p, steps, state = fetch(db, rid)
    out = dict(
        id=rid,
        owner=owner,
        project=p["project"],
        goal=p["goal"],
        basis=p["basis"],
        state=state,
        steps=steps,
    )
    if p["label"].startswith("@13/book/"):
        return dict(out, revision=p["revision"], stages=p["stages"])
    for key, n in steps.items():
        if "id" in n:
            j = job(db, n["id"])
            n.update(queue=j["state"], attempt=j["attempt"], result=j["result"])
    return out


def publish(db):
    import psycopg

    # A failed transition moves to the back of the durable queue, retaining
    # its original event id for idempotent writes across processes and retries.
    rows = db.execute("""with attempts as (
            select id, info->>'seq' as transition_id, max(seq) as last_try,
                   max(case when info->>'event'='memory' then 1 else 0 end) as delivered
            from flow12.events
            where actor=current_user and info->>'event' in ('memory','memory_retry')
            group by id, info->>'seq'
        )
        select e.seq,e.id,r.project,e.info->>'state'
        from flow12.events e join flow12.runs r on e.id=r.id
        left join attempts a on a.id=e.id and a.transition_id=cast(e.seq as text)
        where r.owner=current_user and e.actor=current_user and e.info->>'event'='transition'
        and e.info->>'state' in ('attention','decision','complete')
        and coalesce(a.delivered, 0)=0
        order by coalesce(a.last_try,e.seq), e.seq limit 4""").fetchall()
    for seq, rid, project, state in rows:
        try:
            name = {
                "attention": "Требуется разбор руководителя",
                "decision": "Нужно решение основателя",
                "complete": "Все этапы приняты",
            }[state]
            with psycopg.connect(
                host="/run/ai-office-db",
                port=55439,
                dbname="ai_office",
                user=user,
                connect_timeout=3,
                options="-c statement_timeout=4000",
            ) as mem:
                row = mem.execute(
                    "SELECT * FROM office.record_event(%s,%s,%s,%s,%s,%s,%s,%s,%s::text[])",
                    (
                        uuid.uuid5(rid, "memory" + str(seq)),
                        project,
                        "checkpoint",
                        f"flow12-{rid}-{seq}",
                        0,
                        name + ". План " + str(rid),
                        "Событие очереди Office. Полный протокол через /srv/ai-office/operations-v1/office-flow show "
                        + str(rid),
                        Jsonb(dict(run=str(rid), transition=seq, state=state)),
                        [],
                    ),
                ).fetchone()
            log(db, rid, event="memory", seq=seq, receipt=str(row[0]))
        except psycopg.Error as error:
            log(db, rid, event="memory_retry", seq=seq, sqlstate=error.sqlstate)
            print("memory_retry", rid, error.sqlstate, flush=True)


def registered_plan():
    """Only dispatch projects that can receive checkpoints in shared memory."""
    import psycopg

    plan = json.load(sys.stdin)
    with psycopg.connect(
        host="/run/ai-office-db", port=55439, dbname="ai_office", user=user,
        connect_timeout=3, options="-c statement_timeout=4000 -c default_transaction_read_only=on",
    ) as memory:
        row = memory.execute(
            "SELECT 1 FROM office.registry WHERE project=%s", (plan["project"],)
        ).fetchone()
    require(row is not None, "project_passport_required")
    return plan


def main(args):
    with ops["connect"]() as db:
        cmd = args[0]
        if cmd in ("approve13", "decide13", "check13", "watch13", "retire13"):
            if cmd == "watch13":
                return portfolio(db, cmd)
            return portfolio(db, cmd, registered_plan() if cmd == "approve13" else json.load(sys.stdin))
        if cmd == "tick":
            count = tick(db)
            if db.info.dbname == "office_ops_v1":
                publish(db)
            return count
        if cmd == "observe":
            return bench["observe"](db, *args[1:])
        if cmd == "list":
            return db.execute(
                "select id,owner,project,label,state,updated_at from flow12.runs order by updated_at desc"
            ).fetchall()
        if cmd == "tools":
            return sorted(bench["allowed"](args[1], args[2]))
        if cmd == "show":
            return show(db, args[1])
        if cmd == "history":
            return db.execute(
                "select seq,actor,happened_at,info from flow12.events where id=%s order by seq",
                (args[1],),
            ).fetchall()
        if cmd == "check":
            return validate(json.load(sys.stdin))
        with db.transaction():
            if cmd == "start":
                return create(db, registered_plan())
            return action(db, args[1], cmd, json.load(sys.stdin))


if __name__ == "__main__":
    data = main(sys.argv[1:])
    if sys.argv[1] != "tick":
        print(json.dumps(data, ensure_ascii=False, default=str))
