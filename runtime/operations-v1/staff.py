"""Frozen, shared reference profiles. No OS, customer or approval permissions."""

import hashlib
from functools import lru_cache
import json
import os
from pathlib import Path
import pwd
import sys
import uuid
import runpy

ROOT = Path(__file__).resolve().parent
methods = runpy.run_path(str(ROOT / "methods.py"))
REV = "2482e4e"
SUM = "99d1e3733e3257d9b90b53ef83762f6f2498010ee396a334365df44e04f9b979"
USER = pwd.getpwuid(os.getuid()).pw_name
if USER not in {"ai-first", "ai-second"}:
    raise PermissionError("founder_only")
raw = (ROOT / "profiles.json").read_bytes()
if hashlib.sha256(raw).hexdigest() != SUM:
    raise ValueError("library_changed")
cards = json.loads(raw)
titles = {key: card["title"] for key, card in cards.items()}
routes = {"analysis": "04-04", "architecture": "05-01", "finance": "03-01"}


@lru_cache(maxsize=1)
def assembly():
    return runpy.run_path(str(ROOT / "composition.py"))


def prepare(code, revision=REV, method=None):
    if revision != REV or code not in cards or cards[code]["code"] != code:
        raise ValueError("wrong_revision_or_code")
    card = cards[code]
    meta = {}
    if method is not None:
        meta["office_method"] = methods["select"](code, method)
        card = methods["packet"](card, method)
    card = assembly()["clean"](dict(card, **assembly()["assemble"](code, method)))
    meta["profile_stamp"] = assembly()["stamp"](card)
    return dict(
        **meta,
        code=code,
        revision=REV,
        title=titles[code],
        packet=card,
        manager=code[:2]
        if "-" in code
        else ("founders" if card["duty"]["reports_to"] == "основатели" else "01"),
        display_name="Исполнитель оперативного плана (01-01)"
        if code == "01-01"
        else titles[code],
        rights=[],
        scope="Только черновик по поручению",
    )


def context(environment, order, department, number, draft, revision):
    if environment not in ("training", "office") or department not in routes:
        raise ValueError("invalid_scope")
    argv = sys.argv
    try:
        sys.argv = [argv[0]]
        dialog = runpy.run_path("/srv/ai-office/dialogs-v1/direct.py")
    finally:
        sys.argv = argv
    row = dialog["dialog_context"](
        environment, uuid.UUID(order), department, int(number), uuid.UUID(draft)
    )
    if row["state"] != "ready":
        raise PermissionError(row["state"])
    row.pop("thread", None)
    return dict(card=row, employee=prepare(routes[department], revision))


if __name__ == "__main__":
    if sys.argv[1:] == ["catalog"]:
        result = titles
    elif len(sys.argv) == 3 and sys.argv[1] == "methods":
        result = {k: v["method"] for k, v in methods["library"][sys.argv[2]].items()}
    elif len(sys.argv) in (3, 4) and sys.argv[1] == "prepare":
        result = prepare(
            sys.argv[2], method=sys.argv[3] if len(sys.argv) == 4 else None
        )
    elif sys.argv[1] == "context" and len(sys.argv) == 8:
        result = context(*sys.argv[2:])
    else:
        raise SystemExit(
            "catalog | methods CODE | prepare CODE [NAME] | context ENV ORDER DEPT NUMBER DRAFT REVISION"
        )
    print(json.dumps(result, ensure_ascii=False, default=str))
