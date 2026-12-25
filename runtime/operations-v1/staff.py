"""Frozen, shared reference profiles. No OS, customer or approval permissions."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import sys
import uuid
import runpy

ROOT = Path(__file__).resolve().parent
REV = "2482e4e"
SUM = "000248f566aab5c7e540f41ee89f1cf5f02007d624e9dc264339c1a0d6017206"
USER = pwd.getpwuid(os.getuid()).pw_name
if USER not in {"ai-first", "ai-second"}:
    raise PermissionError("founder_only")
raw = (ROOT / "profiles.json").read_bytes()
if hashlib.sha256(raw).hexdigest() != SUM:
    raise ValueError("library_changed")
cards = json.loads(raw)
titles = {key: card["title"] for key, card in cards.items()}
routes = {"analysis": "04-04", "architecture": "05-01", "finance": "03-01"}


def prepare(code, revision=REV):
    if revision != REV or code not in cards or cards[code]["code"] != code:
        raise ValueError("wrong_revision_or_code")
    card = cards[code]
    return dict(code=code, revision=REV, title=titles[code], packet=card,
                manager=code[:2] if "-" in code else ("01" if code != "01" else "founders"),
                rights=[], scope="Только черновик по поручению")


def context(environment, order, department, number, draft, revision):
    if environment not in ("training", "office") or department not in routes:
        raise ValueError("invalid_scope")
    argv = sys.argv
    try:
        sys.argv = [argv[0]]
        dialog = runpy.run_path("/srv/ai-office/dialogs-v1/direct.py")
    finally:
        sys.argv = argv
    row = dialog["dialog_context"](environment, uuid.UUID(order), department,
                                   int(number), uuid.UUID(draft))
    if row["state"] != "ready":
        raise PermissionError(row["state"])
    row.pop("thread", None)
    return dict(card=row, employee=prepare(routes[department], revision))


if __name__ == "__main__":
    if sys.argv[1:] == ["catalog"]:
        result = titles
    elif sys.argv[1] == "prepare" and len(sys.argv) == 3:
        result = prepare(sys.argv[2])
    elif sys.argv[1] == "context" and len(sys.argv) == 8:
        result = context(*sys.argv[2:])
    else:
        raise SystemExit("catalog | prepare CODE | context ENV ORDER DEPT NUMBER DRAFT REVISION")
    print(json.dumps(result, ensure_ascii=False, default=str))
