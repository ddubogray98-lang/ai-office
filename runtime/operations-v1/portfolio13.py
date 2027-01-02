"""Approved, finite roadmaps. All writes and queue operations share the tick transaction."""

import datetime as dt
import json
import re
from copy import deepcopy

SLOTS = 2
DAILY_ATTEMPTS = 96
RESERVE = 3  # queue attempts per job, including lease recovery
DEPTH = 8
STALE = 1200
BOOK = "@13/book/"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def date(value):
    parsed = dt.datetime.fromisoformat(value)
    require(parsed.tzinfo, "timezone")
    return parsed


def now():
    return dt.datetime.now(dt.timezone.utc)


def number(value):
    return type(value) is int and 0 <= value <= 10**15


def measure(step, criteria, job, clock, finished):
    result = job.get("result") or {}
    readings = result.get("observed") or {}
    require(isinstance(readings, dict), "source")
    require(0 <= (clock - date(finished)).total_seconds() <= STALE, "stale")
    for key in step["read"]:
        sample = readings.get(key)
        require(
            isinstance(sample, dict) and sample and "unavailable" not in sample,
            "source",
        )
    require(
        not result.get("blocked")
        and result.get("marks") == ["ok"] * len(step["checks"]),
        "review",
    )
    proof = {}
    for c in criteria:
        sample = readings[c["source"]]
        value = sample.get(c["field"])
        require(number(value) and c["min"] <= value <= c["max"], "criterion")
        if "timestamp" in c:
            age = (clock - date(sample[c["timestamp"]])).total_seconds()
            require(0 <= age <= c["max_age"], "stale_source")
            proof[c["source"] + "." + c["timestamp"]] = date(
                sample[c["timestamp"]]
            ).isoformat()
        proof[c["source"] + "." + c["field"]] = value
    return proof


class Director:
    def __init__(self, db, api):
        self.db, self.api = db, api
        self.clock = now()
        self.user = api["user"]

    def log(self, rid, event, **info):
        self.api["log"](self.db, rid, event=event, **info)

    def plan(self, book, entry, nodes, attempt):
        step = deepcopy(entry["step"])
        key = step["key"]
        step["code"] = [step["code"], *entry.get("alternates", [])][attempt]
        facts = step.setdefault("facts", [])
        for dep in step.pop("needs"):
            prior = nodes.get(dep)
            if prior:
                facts.append(
                    "Проверено "
                    + dep
                    + " "
                    + prior["job"]
                    + " "
                    + json.dumps(
                        {k: v for k, v in prior["proof"].items() if number(v)},
                        sort_keys=True,
                    )
                )
        step["needs"] = []
        if attempt:
            facts.append(
                "Повторная проверка другим специалистом. Причина "
                + nodes.get(key, {}).get("reason", "проверка")
            )
        label = f"@13/run/{book['revision']}/{key}/{attempt}"
        return self.api["validate"](
            dict(
                project=book["project"],
                label=label,
                goal=book["goal"],
                basis=book["basis"],
                until=entry["until"],
                steps=[step],
            )
        )

    def check(self, book):
        require(
            set(book) == {"project", "revision", "goal", "basis", "stages"},
            "book_fields",
        )
        require(re.fullmatch("[a-z0-9_-]{1,32}", book["revision"]), "revision")
        require(type(book["stages"]) is list and 1 <= len(book["stages"]) <= 32, "size")
        depths = {}
        for entry in book["stages"]:
            require(
                {"step", "criteria", "until"}
                <= set(entry)
                <= {"step", "criteria", "until", "alternates"},
                "stage",
            )
            step = entry["step"]
            key = step["key"]
            deps = step["needs"]
            require(
                type(deps) is list
                and len(set(deps)) == len(deps) <= 6
                and set(deps) <= depths.keys()
                and key not in depths,
                "cycle",
            )
            depths[key] = 1 + max((depths[x] for x in deps), default=0)
            require(depths[key] <= DEPTH, "depth")
            require(len(step.get("facts", [])) + len(deps) + 1 <= 12, "facts_limit")
            require("research" not in step, "use_alternates")
            if "after" in step:
                require(date(step["after"]) < date(entry["until"]), "schedule")
            roles = entry.get("alternates", [])
            require(
                type(roles) is list
                and len(roles) <= 2
                and len(set([step["code"], *roles])) == 1 + len(roles),
                "alternates",
            )
            for attempt in range(len(roles) + 1):
                self.plan(book, entry, {}, attempt)
            criteria = entry["criteria"]
            require(type(criteria) is list and 1 <= len(criteria) <= 4, "criteria")
            for c in criteria:
                base = {"source", "field", "min", "max"}
                require(
                    set(c) in (base, base | {"timestamp", "max_age"})
                    and c["source"] in step["read"]
                    and re.fullmatch("[a-zA-Z0-9_]{1,40}", c["field"])
                    and number(c["min"])
                    and number(c["max"])
                    and c["min"] <= c["max"],
                    "metric",
                )
                if "timestamp" in c:
                    require(
                        isinstance(c.get("timestamp"), str)
                        and re.fullmatch("[a-zA-Z0-9_]{1,40}", c["timestamp"])
                        and number(c.get("max_age"))
                        and c["max_age"] > 0,
                        "freshness",
                    )
        return dict(book, label=BOOK + book["revision"])

    def approve(self, payload):
        book = self.check(payload)
        rows = self.db.execute(
            "select label,state from flow12.runs where project=%s", (book["project"],)
        ).fetchall()
        if not any(label == book["label"] for label, _ in rows):
            require(
                all(
                    state == "complete"
                    or (label.startswith("@13/run/") and state != "active")
                    or (label.startswith(BOOK) and state == "paused")
                    for label, state in rows
                ),
                "project_conflict",
            )
        return self.api["persist"](self.db, book)

    def retire(self, data):
        rid = data["id"]
        _, book, nodes, status = self.api["fetch"](self.db, rid, True)
        require(
            book["label"].startswith(BOOK)
            and status == "active"
            and self.api["nonempty"](data["reason"], 900),
            "retire",
        )
        for n in nodes.values():
            if n["state"] in ("work", "decision"):
                job = self.api["job"](self.db, n["job"])
                require(
                    job["owner"] == self.user
                    and job["spec"]["data"]["office_flow"]["run"] == n["run"],
                    "scope_changed",
                )
                if job["state"] in ("queued", "running", "review"):
                    self.api["ops"]["call"](
                        self.db,
                        "pause",
                        dict(id=n["job"], feedback="Office13: редакция снята"),
                    )
                    require(
                        self.api["job"](self.db, n["job"])["state"] == "paused",
                        "pause_race",
                    )
                n.update(state="attention", reason="Редакция снята")
                self.close_job(n, "paused")
        self.api["save"](self.db, rid, nodes, "paused")
        self.log(rid, "retired13", reason=data["reason"])
        return rid

    def finish_time(self, job):
        events = self.api["ops"]["call"](self.db, "history", dict(id=job["id"]))[
            "items"
        ]
        rows = [
            e
            for e in events
            if e["action"] == "finish"
            and e["attempt"] == job["attempt"]
            and e["id"] == job["id"]
        ]
        require(
            len(rows) == 1
            and rows[0]["state"] == "review"
            and rows[0]["result"] == job["result"],
            "stale",
        )
        return rows[0]["at"]

    def decision(self, data):
        rid = data["id"]
        _, book, nodes, status = self.api["fetch"](self.db, rid, True)
        n = nodes[data["step"]]
        require(
            book["label"].startswith(BOOK)
            and status == "active"
            and n["state"] == "decision"
            and n["job"] == data["job"]
            and n["review_attempt"] == data["attempt"]
            and type(data["accept"]) is bool
            and self.api["nonempty"](data["reason"], 900),
            "stale_decision",
        )
        current = self.api["job"](self.db, n["job"])
        require(
            current["state"] == "review"
            and current["attempt"] == data["attempt"]
            and current["owner"] == self.user
            and current["id"] == n["job"]
            and current["spec"]["data"]["office_flow"]["run"] == n["run"],
            "stale_decision",
        )
        if data["accept"]:
            require(self.api["current_sources"](current), "stale_sources14")
            stage = next(s for s in book["stages"] if s["step"]["key"] == data["step"])
            require(self.clock < date(stage["until"]), "expired")
            measure(
                stage["step"],
                stage["criteria"],
                current,
                self.clock,
                self.finish_time(current),
            )
        n.update(state="work", approved=data["accept"], decision=data["reason"])
        self.api["save"](self.db, rid, nodes, status)
        self.log(rid, "decision13", details=data)
        return rid

    def close_job(self, n, state):
        _, _, steps, _ = self.api["fetch"](self.db, n["run"], True)
        child = next(iter(steps.values()))
        child.update(
            state="done" if state == "complete" else "attention", reason=n["reason"]
        )
        self.api["save"](self.db, n["run"], steps, state)
        self.log(n["run"], "stage13", state=state, reason=n["reason"])

    def pause_active(self, job, reason):
        if job["state"] not in ("queued", "running", "review"):
            return
        self.api["ops"]["call"](
            self.db, "pause", dict(id=job["id"], feedback="Office13: " + reason)
        )
        current = self.api["job"](self.db, job["id"])
        require(
            current["state"] == "paused"
            and current["id"] == job["id"]
            and current["owner"] == self.user
            and current["spec"] == job["spec"],
            "pause_race",
        )

    def inspect(self, rid, entry, n):
        j = self.api["job"](self.db, n["job"])
        _, plan, steps, status = self.api["fetch"](self.db, n["run"], True)
        step = plan["steps"][0]
        spec = j["spec"]
        require(
            status == "active"
            and j["owner"] == self.user
            and j["id"] == n["job"] == steps[step["key"]]["id"]
            and j["project"] == spec["project"] == plan["project"]
            and spec["code"] == step["code"]
            and spec["checks"] == step["checks"]
            and spec["task"] == step["task"]
            and spec["data"]["office_flow"]
            == dict(
                run=n["run"],
                step=step["key"],
                research=False,
                read=step["read"],
                compute=step.get("compute"),
            ),
            "scope_changed",
        )
        state = j["state"]
        if "review_attempt" in n and (
            state != "review" or n["review_attempt"] != j["attempt"]
        ):
            reason = "Изменились статус или попытка после запроса решения"
            self.pause_active(j, reason)
            n.update(state="attention", reason=reason)
            self.close_job(n, "attention")
            self.log(
                rid,
                "stale_decision13",
                job=n["job"],
                current=state,
                attempt=j["attempt"],
            )
            return
        expired = self.clock >= date(entry["until"])
        denied = n.get("approved") is False
        if state in ("queued", "running") and not expired:
            if (self.clock - date(j["updated_at"])).total_seconds() > STALE:
                n["reason"] = "Задание без движения более 20 минут"
            return
        reason = "Срок истёк" if expired else "Решение отклонено" if denied else state
        if state == "review" and not expired and not denied:
            try:
                require(self.api["current_sources"](j), "stale_source")
                finished = self.finish_time(j)
                proof = measure(step, entry["criteria"], j, self.clock, finished)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                reason = (
                    str(exc)
                    if isinstance(exc, ValueError)
                    and str(exc)
                    in (
                        "source",
                        "calculation",
                        "review",
                        "criterion",
                        "stale",
                        "stale_source",
                    )
                    else "invalid_observation"
                )
            else:
                if step.get("gate") == "founder" and not n.get("approved"):
                    n.update(
                        state="decision",
                        review_attempt=j["attempt"],
                        reason="Требуется решение основателя",
                        proof=proof,
                    )
                    return
                result = self.api["ops"]["call"](
                    self.db,
                    "review",
                    dict(
                        id=j["id"],
                        attempt=j["attempt"],
                        accept=True,
                        feedback="Office13: критерии выполнены",
                    ),
                )
                require(result["state"] == "accepted", "review_race")
                n.update(
                    state="done",
                    reason="Показатели проверены",
                    proof=proof,
                    accepted_at=self.clock.isoformat(),
                )
                self.close_job(n, "complete")
                self.log(
                    rid,
                    "accepted13",
                    job=n["job"],
                    run=n["run"],
                    role=n["role"],
                    attempt=j["attempt"],
                    finished_at=finished,
                    step=step["key"],
                    proof=proof,
                    criteria=entry["criteria"],
                )
                return
        self.pause_active(j, reason)
        retry = (
            not expired
            and not denied
            and state in ("review", "blocked")
            and n["attempt"] < len(entry.get("alternates", []))
        )
        n.update(state="retry" if retry else "attention", reason=reason)
        self.close_job(n, "attention")
        self.log(rid, "failed13", job=n["job"], reason=reason, retry=retry)

    def issue(self, rid, book, entry, nodes):
        key = entry["step"]["key"]
        n = nodes[key]
        attempt = n.get("attempt", -1) + 1
        plan = self.plan(book, entry, nodes, attempt)
        child = self.api["create"](self.db, plan, managed=True)
        _, _, steps, status = self.api["fetch"](self.db, child, True)
        require(not steps and status == "active", "duplicate")
        node = {}
        self.api["send"](self.db, child, plan, plan["steps"][0], {}, node)
        self.api["save"](self.db, child, {key: node}, "active")
        n.clear()
        n.update(
            state="work",
            run=child,
            job=node["id"],
            attempt=attempt,
            role=node["assignee"],
        )
        self.log(rid, "dispatch13", step=key, **n)

    def process(self, rid, book, nodes):
        for entry in book["stages"]:
            step = entry["step"]
            key = step["key"]
            n = nodes.setdefault(key, dict(state="waiting"))
            if n["state"] in ("work", "decision"):
                candidate = deepcopy(n)
                try:
                    with self.db.transaction():
                        self.inspect(rid, entry, candidate)
                except Exception as exc:
                    n["reason"] = "Ошибка сверки " + type(exc).__name__
                    if isinstance(exc, ValueError) and str(exc) == "scope_changed":
                        n.update(
                            state="attention",
                            reason="Изменились полномочия или версия задания",
                        )
                else:
                    nodes[key] = candidate
            elif n["state"] in ("waiting", "retry"):
                if self.clock >= date(entry["until"]):
                    n.update(state="attention", reason="Истёк срок полномочий")
                    continue
                missing = [
                    dep for dep in step["needs"] if nodes[dep]["state"] != "done"
                ]
                if missing:
                    n["reason"] = "Ожидание " + ", ".join(missing)
                elif "after" in step and date(step["after"]) > self.clock:
                    n["reason"] = "Запланировано " + step["after"]
                else:
                    n["ready"] = True

    def cycle(self):
        rows = self.db.execute("""select r.id,r.updated_at,coalesce(max(e.seq),0) as turn
            from flow12.runs r left join flow12.events e on e.id=r.id and e.info->>'event'='dispatch13'
            where r.owner=current_user and r.label like '@13/book/%' and r.state='active'
            group by r.id,r.updated_at order by turn,r.updated_at,r.id""").fetchall()
        pending = []
        for raw, updated, _ in rows:
            rid = str(raw)
            _, book, nodes, _ = self.api["fetch"](self.db, rid, True)
            old = deepcopy(nodes)
            if (self.clock - updated).total_seconds() > STALE and not any(
                n.get("idle") for n in nodes.values()
            ):
                self.log(rid, "idle13", since=updated.isoformat())
                nodes.setdefault(
                    book["stages"][0]["step"]["key"], dict(state="waiting")
                )["idle"] = True
            self.process(rid, book, nodes)
            pending.append((rid, book, nodes, old))
        if not pending:
            return 0
        busy = self.db.execute(
            "select count(*) from flow12.counts where state in ('queued','running')"
        ).fetchone()[0]
        used = (
            self.db.execute(
                """select count(*) from flow12.events where info->>'event'='dispatch13'
            and happened_at >= %s""",
                (self.clock - dt.timedelta(days=1),),
            ).fetchone()[0]
            * RESERVE
        )
        for rid, book, nodes, old in pending:
            sent = False
            for entry in book["stages"]:
                key = entry["step"]["key"]
                n = nodes[key]
                if not n.pop("ready", False):
                    continue
                if used + RESERVE > DAILY_ATTEMPTS:
                    n["wait"] = "Исчерпан бюджет за 24 часа"
                elif busy >= SLOTS or sent:
                    n["wait"] = "Ожидание очереди"
                else:
                    prior = deepcopy(n)
                    try:
                        with self.db.transaction():
                            self.issue(rid, book, entry, nodes)
                    except Exception as exc:
                        failures = prior.get("failures", 0) + 1
                        nodes[key] = dict(
                            prior,
                            failures=failures,
                            wait="Ошибка выдачи " + type(exc).__name__,
                        )
                        if failures >= 3:
                            nodes[key].update(
                                state="attention", reason="Три ошибки выдачи подряд"
                            )
                        self.log(
                            rid,
                            "issue_error13",
                            step=key,
                            error=type(exc).__name__,
                            failures=failures,
                        )
                    else:
                        busy += 1
                        used += RESERVE
                        sent = True
            if nodes != old:
                status = (
                    "complete"
                    if all(n["state"] == "done" for n in nodes.values())
                    else "active"
                )
                self.api["save"](self.db, rid, nodes, status)
                for flag in ("decision", "attention"):
                    changed = [
                        k
                        for k, n in nodes.items()
                        if n["state"] == flag and old.get(k, {}).get("state") != flag
                    ]
                    if changed:
                        self.log(rid, "transition", state=flag, affected=changed)
                self.log(
                    rid,
                    "transition" if status == "complete" else "progress13",
                    state=status,
                    steps={k: n["state"] for k, n in nodes.items()},
                )
        return len(rows)

    def command(self, cmd, payload):
        if cmd == "approve13":
            return self.approve(payload)
        if cmd == "check13":
            return self.check(payload)
        if cmd == "decide13":
            return self.decision(payload)
        if cmd == "retire13":
            return self.retire(payload)
        if cmd == "watch13":
            rows = self.db.execute("""select id,project,plan,steps,updated_at from flow12.runs
                where owner=current_user and label like '@13/book/%' and state='active'""").fetchall()
            return [
                dict(
                    id=str(rid),
                    project=project,
                    goal=plan["goal"],
                    stages=plan["stages"],
                    nodes=nodes,
                    idle=(self.clock - updated).total_seconds() > STALE,
                    expired=[
                        s["step"]["key"]
                        for s in plan["stages"]
                        if date(s["until"]) <= self.clock
                        and nodes.get(s["step"]["key"], {}).get("state") != "done"
                    ],
                )
                for rid, project, plan, nodes, updated in rows
            ]
        require(cmd == "cycle", "command")
        return self.cycle()
