"""Founder document workflow. PostgreSQL selects the authoritative immutable Git snapshot."""

import time
import syslog
import difflib
import hashlib
import json
import os
import pwd
import re
import socket
import uuid
from typing import Literal
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

ACTOR = pwd.getpwuid(os.getuid()).pw_name
USERS = {"ai-first", "ai-second"}
if ACTOR not in USERS:
    raise PermissionError()
DB = {"training": "office_training", "office": "ai_office"}
MCP = FastMCP("company_documents", log_level="ERROR")
SLUG = r"^[a-z0-9][a-z0-9_-]{0,62}$"


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    env: Literal["training", "office"]
    project: str = Field(pattern=SLUG)
    doc: str = Field(pattern=SLUG)


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    owner: str
    source: str
    decision: str
    requirement: str
    task: str
    implementation: str
    test: str
    risks: str
    markdown: str
    depends: list[str] = []
    questions: list[str] = []


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "create",
        "open",
        "save",
        "rebase",
        "withdraw",
        "archive",
        "merge",
        "review",
        "assemble",
        "audit",
        "publish",
        "rollback",
    ]
    request: uuid.UUID
    reason: str = Field(min_length=5, max_length=1500)
    section: str = ""
    base: int = Field(default=0, ge=0)
    token: str = ""
    content: Section | None = None
    goal: str = ""
    scope: str = ""
    owners: dict[str, str] = {}
    release: int = 0
    confirmation: str = ""


class Block(Exception):
    pass


def check(ok, why):
    if not ok:
        raise Block(why)


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(
        (obj if isinstance(obj, str) else dump(obj)).encode()
    ).hexdigest()


def store(ctx, **args):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(12)
        s.connect("/run/ai-office-vault.sock")
        b = dump(dict(ctx.model_dump(), **args)).encode()
        check(len(b) < 3700000, "snapshot_limit")
        s.sendall(b + b"\n")
        with s.makefile("rb") as f:
            r = json.loads(f.readline(4194305))
        check(
            "error" not in r and re.fullmatch("[0-9a-f]{40}", r["commit"]),
            "vault_failed",
        )
        return r


def clean(x):
    return isinstance(x, str) and x.strip() and len(x) <= 32000 and "\0" not in x


def version(st, k):
    return st["sections"].get(k, {}).get("v", 0)


def validate(st, k, c):
    deps = c["depends"]
    check(
        all(clean(v) for n, v in c.items() if n not in ("depends", "questions"))
        and all(map(clean, c["questions"])),
        "incomplete",
    )
    check(c["owner"] == st["owners"][k], "wrong_owner")
    check(
        len(set(deps)) == len(deps)
        and all(j in st["owners"] and j != k and version(st, j) for j in deps),
        "dependency_missing",
    )
    check(not affected(st, k).intersection(deps), "cycle")


def affected(st, k):
    seen = {k}
    while True:
        extra = {
            j
            for j, x in st["sections"].items()
            if seen.intersection(x["content"]["depends"])
        }
        if not extra - seen:
            return seen - {k}
        seen |= extra


def stale(st):
    bad = {
        j for j, x in st["sections"].items() if x["deps"] != versions(st, x["content"])
    }
    return sorted(bad.union(*(affected(st, k) for k in bad)))


def versions(st, c):
    return {j: version(st, j) for j in c["depends"]}


def render(k, x):
    c = x["content"]
    lines = [
        f"## {k} · {c['title']} · v{x['v']}",
        f"Автор {x['author']}. Ответственный {c['owner']}.",
        c["markdown"],
    ]
    for label, key in [
        ("Основание", "source"),
        ("Решение", "decision"),
        ("Требование", "requirement"),
        ("Задача", "task"),
        ("Реализация", "implementation"),
        ("Проверка", "test"),
        ("Риски", "risks"),
    ]:
        lines.append("**" + label + "** — " + c[key])
    lines.extend(
        [
            "Зависимости — "
            + (", ".join(f"{i} v{v}" for i, v in sorted(x["deps"].items())) or "нет"),
            "Вопросы — " + ("; ".join(c["questions"]) or "нет"),
            "Причина правки — " + x["reason"],
        ]
    )
    return "\n\n".join(lines) + "\n"


def files(st):
    out = {"state.json": dump(st)}
    for k, x in st["sections"].items():
        out["section-" + k + ".md"] = render(k, x)
    for x in st["drafts"].values():
        if x["content"]:
            out["draft-" + x["token"] + ".md"] = render(x["key"], x)
    if st.get("candidate"):
        out["specification.md"] = st["candidate"]["text"]
    if st.get("published"):
        out["published.md"] = st["published"]["text"]
    return out


def compare(before, after):
    return "".join(
        difflib.unified_diff(
            before.splitlines(True), after.splitlines(True), "Действует", "Предложено"
        )
    )


def status(st, now):
    return dict(
        goal=st["goal"],
        scope=st["scope"],
        owners=st["owners"],
        sections={
            k: dict(version=x["v"], author=x["author"], review=x.get("review"))
            for k, x in st["sections"].items()
        },
        stale=stale(st),
        drafts={
            k: dict(
                token=v["token"],
                base=v["base"],
                active=now < v["until"],
                changed=v["base"] != version(st, v["key"]),
                saved=v["saved"],
            )
            for k, v in st["drafts"].items()
        },
        candidate={k: v for k, v in (st.get("candidate") or {}).items() if k != "text"},
        publication={
            k: v for k, v in (st.get("published") or {}).items() if k != "text"
        },
        published=(st.get("published") or {}).get("release"),
        releases=st["releases"],
    )


def mutate(st, c, now, restore):
    a, k, t = c.action, c.section, str(c.request)
    check(clean(c.reason), "missing_reason")
    if a == "create":
        check(
            not st
            and clean(c.goal)
            and clean(c.scope)
            and 0 < len(c.owners) <= 60
            and all(
                len(i) <= 55 and re.fullmatch(SLUG, i) and clean(v)
                for i, v in c.owners.items()
            ),
            "invalid_passport",
        )
        check(
            len(c.goal.encode()) + len(c.scope.encode()) <= 16000, "passport_size_limit"
        )
        st.update(
            goal=c.goal,
            scope=c.scope,
            owners=c.owners,
            sections={},
            drafts={},
            releases=[],
        )
        return
    check(st, "unknown_document")
    drafts, parts = st["drafts"], st["sections"]
    key = ACTOR + "/" + k
    d = drafts.get(key)
    if a in ("open", "save", "rebase", "withdraw", "merge", "review"):
        check(k in st["owners"], "unknown_section")
    if a == "archive":
        victim = next(
            (i for i, x in drafts.items() if x["token"] == c.token and x["key"] == k),
            None,
        )
        check(
            victim
            and now >= drafts[victim]["until"]
            and c.confirmation == "В архив " + c.token,
            "not_expired_or_unconfirmed",
        )
        del drafts[victim]
        return
    if a == "open":
        check(not d and c.base == version(st, k), "busy_or_stale")
        old = parts.get(k, {})
        drafts[key] = dict(
            key=k,
            author=ACTOR,
            base=c.base,
            v=c.base + 1,
            token=t,
            until=now + 1800,
            content=old.get("content"),
            deps=old.get("deps", {}),
            reason=c.reason,
            saved=False,
        )
        return
    if a in ("save", "rebase", "withdraw", "merge"):
        check(d and d["token"] == c.token, "wrong_draft")
        if a == "withdraw":
            del drafts[key]
            return
        if a in ("save", "rebase"):
            check(c.content, "content_required")
            if a == "rebase":
                check(
                    c.base == version(st, k) and c.confirmation == "Сверено",
                    "need_explicit_reconciliation",
                )
                d.update(base=c.base, v=c.base + 1)
            content = c.content.model_dump()
            validate(st, k, content)
            if a == "save":
                check(
                    all(version(st, j) == v for j, v in d["deps"].items()),
                    "rebase_required",
                )
            d.update(
                content=content,
                token=t,
                until=now + 1800,
                deps=versions(st, content),
                reason=c.reason,
                saved=True,
            )
            return
        check(d["saved"] and now < d["until"], "save_or_renew")
        check(
            d["base"] == version(st, k) and versions(st, d["content"]) == d["deps"],
            "conflict",
        )
        validate(st, k, d["content"])
        check(c.confirmation == "Принять " + c.token, "confirm_impact")
        parts[k] = dict(d, reason=c.reason)
        del drafts[key]
        st.pop("candidate", None)
        return
    if a == "review":
        check(
            k in parts
            and parts[k]["v"] == c.base
            and k not in stale(st)
            and not parts[k]["content"]["questions"],
            "not_reviewable",
        )
        parts[k]["review"] = dict(actor=ACTOR, reason=c.reason)
        st.pop("candidate", None)
        return
    check(
        not any(x["saved"] or now < x["until"] for x in drafts.values()),
        "unresolved_drafts",
    )
    if a == "assemble":
        check(
            parts.keys() == st["owners"].keys()
            and not stale(st)
            and all(x.get("review") for x in parts.values()),
            "incomplete_or_stale",
        )
        manifest = {j: x["v"] for j, x in sorted(parts.items())}
        body = (
            "# Техническое задание · "
            + st["project"]
            + " / "
            + st["doc"]
            + "\n\n"
            + st["goal"]
            + "\n\nГраницы — "
            + st["scope"]
            + "\n\n"
        )
        for j in manifest:
            body += render(j, parts[j]) + "\n"
        st["candidate"] = dict(
            token=t,
            text=body,
            sha256=digest(body),
            manifest=manifest,
            assembler=ACTOR,
            changes=c.reason,
        )
        return
    candidate = st.get("candidate")
    if a == "rollback":
        check(
            c.release > 0
            and c.base == len(st["releases"])
            and c.release <= c.base
            and c.confirmation == f"Восстановить {c.release} вместо {c.base}",
            "wrong_release",
        )
        prev = restore(st["releases"][c.release - 1])
        check(
            prev["release"] == c.release and digest(prev["text"]) == prev["sha256"],
            "invalid_snapshot",
        )
        candidate = dict(prev, restored_from=c.release)
    else:
        check(candidate and candidate["token"] == c.token, "wrong_candidate")
        if a == "audit":
            check(ACTOR != candidate["assembler"], "independent_audit_required")
            candidate.update(audit=dict(actor=ACTOR, reason=c.reason))
            return
        check(
            candidate.get("audit")
            and c.confirmation == "Утверждаю " + c.token
            and c.base == len(st["releases"]),
            "approval_required",
        )
    st["published"] = dict(
        candidate, release=len(st["releases"]) + 1, approver=ACTOR, reason=c.reason
    )
    st["releases"].append(t)
    st.pop("candidate", None)


def work(ctx, c=None, revision=0, section=""):
    name = "spec-" + ctx.doc
    now = int(time.time())
    with psycopg.connect(
        host="/run/ai-office-db",
        port=55439,
        dbname=DB[ctx.env],
        user=ACTOR,
        connect_timeout=3,
        options="-c statement_timeout=15000 -c idle_in_transaction_session_timeout=30000",
        row_factory=dict_row,
    ) as db:

        def one(sql, *args):
            return db.execute(sql, args).fetchone()

        check(
            one("SELECT project FROM office.registry WHERE project=%s", ctx.project),
            "unknown_project",
        )
        if c:
            one(
                "SELECT pg_advisory_xact_lock(7521,hashtext(%s))",
                ctx.project + "/" + name,
            )
            fingerprint = digest([ctx.model_dump(), c.model_dump(mode="json")])
            prior = one(
                "SELECT id,version,details,object_key,project FROM office.history WHERE actor=%s AND request_id=%s",
                ACTOR,
                c.request,
            )
            if prior:
                check(
                    prior["version"]
                    and prior["project"] == ctx.project
                    and prior["object_key"] == name
                    and prior["details"].get("input") == fingerprint,
                    "reused_request",
                )
                return dict(
                    state="replayed",
                    event=prior["id"],
                    revision=prior["version"],
                    commit=prior["details"]["commit"],
                )
            check(
                not one(
                    "SELECT id FROM office.history WHERE project=%s AND kind='document' AND object_key=%s AND request_id=%s",
                    ctx.project,
                    name,
                    c.request,
                ),
                "reused_request",
            )

        def history(filter, arg):
            return one(
                "SELECT id,version,details FROM office.history WHERE project=%s AND kind='document' AND object_key=%s AND version IS NOT NULL AND "
                + filter,
                ctx.project,
                name,
                arg,
            )

        def load(row):
            check(row and row["details"].get("commit"), "missing_snapshot")
            data = store(ctx, op="get", commit=row["details"]["commit"])
            snap = json.loads(data["files"]["state.json"])
            check(
                data["commit"] == row["details"]["commit"]
                and snap["revision"] == row["version"]
                and snap["project"] == ctx.project
                and snap["doc"] == ctx.doc
                and files(snap) == data["files"],
                "snapshot_mismatch",
            )
            return snap, data["path"]

        row = (
            history("version=%s", revision)
            if revision
            else one(
                "SELECT id,version,details FROM office.current_memory WHERE project=%s AND kind='document' AND object_key=%s",
                ctx.project,
                name,
            )
        )
        if not row and not c:
            return dict(state="missing")
        st, path = load(row) if row else ({}, None)
        base = row["version"] if row else 0
        if not c:
            view = status(st, now)
            if section:
                check(section in st["owners"], "unknown_section")
                part = st["sections"].get(section)
                current = render(section, part) if part else ""
                view.update(
                    current=part, impact=sorted(affected(st, section)), variants={}
                )
                for k, v in st["drafts"].items():
                    if v["key"] == section and v["content"]:
                        view["variants"][k] = dict(
                            draft=v, diff=compare(current, render(section, v))
                        )
            else:
                view["diff"] = (
                    compare(
                        (st.get("published") or {}).get("text", ""),
                        st["candidate"]["text"],
                    )
                    if st.get("candidate")
                    else None
                )
            return dict(
                state="ready",
                revision=base,
                path=path,
                commit=row["details"]["commit"],
                **view,
            )

        def restore(token):
            return load(
                history(
                    "request_id=%s AND details->>'action' IN ('publish','rollback')",
                    uuid.UUID(token),
                )
            )[0]["published"]

        mutate(st, c, int(time.time()), restore)
        st.update(project=ctx.project, doc=ctx.doc, revision=base + 1)
        payload = files(st)
        if c.action in ("open", "save", "rebase", "merge", "create"):
            working = {
                key: value
                for key, value in st.items()
                if key not in ("candidate", "published")
            }
            check(len(dump(files(working)).encode()) <= 1050000, "document_size_limit")
            check(
                sum(len(render(k, x).encode()) for k, x in st["sections"].items())
                <= 260000,
                "section_size_limit",
            )
        data = store(
            ctx,
            op="put",
            files=payload,
            parent=row["details"]["commit"] if row else None,
        )
        details = dict(
            commit=data["commit"],
            input=fingerprint,
            action=c.action,
            section=c.section,
            stale=stale(st),
            release=len(st["releases"]),
        )
        recipients = (
            list(USERS - {ACTOR})
            if c.action
            in ("archive", "merge", "publish", "rollback", "assemble", "audit")
            else []
        )
        r = one(
            "SELECT * FROM office.record_event(%s,%s,'document',%s,%s,%s,%s,%s,%s::text[])",
            c.request,
            ctx.project,
            name,
            base,
            f"ТЗ {ctx.doc} · {c.action} {c.section} · v{base + 1}",
            c.reason,
            Jsonb(details),
            recipients,
        )
        check(r["outcome"] == "accepted", "concurrent_edit")
        return dict(
            state="saved",
            revision=r["revision"],
            event=r["event_id"],
            path=data["path"],
            **details,
        )


def invoke(ctx, *args, **kwargs):
    try:
        return work(ctx, *args, **kwargs)
    except Block as e:
        code = str(e)
    except (OSError, ValueError, psycopg.Error, KeyError, TypeError) as e:
        code = type(e).__name__
        syslog.syslog(syslog.LOG_ERR, f"company_documents {ACTOR} {ctx.project} {code}")
        return dict(state="unconfirmed", code=code)
    syslog.syslog(syslog.LOG_WARNING, f"company_documents {ACTOR} {ctx.project} {code}")
    return dict(state="blocked", code=code)


@MCP.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def document_view(scope: Scope, revision: int = 0, section: str = "") -> dict:
    """Паспорт, выпуск, занятость, версии. С section — варианты, различия и последствия. revision=0 текущая, иначе номер события документа по порядку."""
    return invoke(scope, revision=revision, section=section)


@MCP.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, openWorldHint=False
    )
)
def document_change(scope: Scope, change: Change) -> dict:
    """Изменить ТЗ по регламенту office-documents. Новый request UUID на действие, точный повтор с тем же UUID. Публикация, замена и откат только по явному решению основателя."""
    return invoke(scope, change)


if __name__ == "__main__":
    MCP.run(transport="stdio")
