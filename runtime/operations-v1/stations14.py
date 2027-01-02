"""Trusted local product registry. No user-specified file or command."""

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
REGISTRY = Path("/etc/ai-office/products14.json")
TEMPLATE = ROOT / "products14.json"
RUNNER = ROOT / "checks14.py"
checks = runpy.run_path(str(RUNNER))
ACTIONS = checks["ACTIONS"]
ROLES = {
    "07-01": {"syntax", "functions"},
    "07-04": {"layout"},
    "07-02": {"unique_ids", "total_sql"},
    "09-02": {"unique_ids", "total_sql"},
    "04-01": {"statistics"},
    "04-07": {"statistics"},
    "04-04": {"balance_1c"},
    "07-03": {"balance_1c"},
    "08-01": {"compare", "layout"},
    "08-02": {"compare", "syntax"},
    "09-01": {"capacity"},
    "09-04": {"stages", "capacity"},
    "14-01": {"compare", "statistics"},
}
LEGACY = frozenset()
LANG = {"python", "javascript", "sql"}


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate_key")
    return result


def pack(value):
    return json.dumps(
        value, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(value):
    return hashlib.sha256(pack(value)).hexdigest()


def fresh(stamp, ttl):
    when = dt.datetime.fromisoformat(stamp)
    if (
        not when.tzinfo
        or not 0
        <= dt.datetime.now(dt.timezone.utc).timestamp() - when.timestamp()
        < ttl
    ):
        raise ValueError("stale")


def validate(project, record, seal=False):
    require = checks["require"]
    require(project not in LEGACY and re.fullmatch("[a-z0-9][a-z0-9_-]{0,62}", project))
    require(
        set(record) == {"roles", "sources", "required"}
        and type(record["required"]) is dict
        and set(record["required"]) == set(record["roles"])
        and type(record["roles"]) is dict
        and record["roles"]
    )
    used = set()
    for code, rights in record["roles"].items():
        require(
            code in ROLES and type(rights) is list and len(set(rights)) == len(rights)
        )
        require(set(rights) <= ROLES[code] | {"queue"})
        require(set(rights) & ROLES[code])
        required = record["required"][code]
        require(
            type(required) is list and 1 <= len(set(required)) == len(required) <= 2
        )
        require(set(required) <= set(rights) & ROLES[code])
        require(
            {ACTIONS[x] for x in required}
            == {ACTIONS[x] for x in rights if x in ACTIONS}
        )
        used.update(ACTIONS[x] for x in required)
    require(set(record["sources"]) == used)
    for kind, src in record["sources"].items():
        require(
            set(src)
            == (
                {"origin", "revision", "captured", "data"}
                if seal
                else {"origin", "revision", "captured", "data", "sha256"}
            )
        )
        for key in ("origin", "revision"):
            require(re.fullmatch("[A-Za-z0-9_-]{1,80}", src[key]))
        require(len(pack(src["data"])) <= 32768)
        checks["validate"](kind, src["data"])
        expected = digest(
            [project, kind, {k: v for k, v in src.items() if k != "sha256"}]
        )
        if seal:
            fresh(src["captured"], 86400)
            src["sha256"] = expected
        elif src["sha256"] != expected:
            raise ValueError("provenance")
    return record


def trusted(info, gid, directory=False):
    kind, mode = (stat.S_ISDIR, 0o750) if directory else (stat.S_ISREG, 0o640)
    if (
        not kind(info.st_mode)
        or info.st_uid != 0
        or info.st_gid != gid
        or stat.S_IMODE(info.st_mode) != mode
        or (not directory and info.st_nlink != 1)
    ):
        raise PermissionError("registry_permissions")


def installed():
    if os.name != "posix":
        return None
    import grp

    try:
        parent = REGISTRY.parent.lstat()
    except FileNotFoundError:
        return None
    gid = grp.getgrnam("ai-office").gr_gid
    trusted(parent, gid, directory=True)
    try:
        fd = os.open(REGISTRY, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        trusted(os.fstat(stream.fileno()), gid)
        return stream.read(1048577)


def registry(path=None):
    raw = installed() if path is None else None
    template = raw is None and path is None
    if raw is None:
        path = TEMPLATE if template else path
        if path.is_symlink() or path.resolve() != path or not path.is_file():
            raise PermissionError("registry_path")
        with path.open("rb") as stream:
            raw = stream.read(1048577)
    if len(raw) > 1048576:
        raise ValueError("registry_size")
    records = json.loads(raw, object_pairs_hook=unique)
    if type(records) is not dict or (template and records):
        raise ValueError("registry")
    return {p: validate(p, r) for p, r in records.items()}


def allowed(project, code):
    rights = set(registry().get(project, {}).get("roles", {}).get(code, []))
    return rights | {ACTIONS[x] for x in rights if x in ACTIONS}


def execute(action, data):
    # Only the fixed runner sees the copy. No arbitrary program is executed here.
    with tempfile.TemporaryDirectory(
        dir=ROOT if os.name == "nt" else None, prefix="station14-"
    ) as tmp:
        path = Path(tmp) / "sample.json"
        path.write_bytes(pack(data))
        env = {
            k: os.environ[k]
            for k in ("SystemRoot", "WINDIR", "LANG")
            if k in os.environ
        }
        env.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, HOME=tmp, PYTHONUTF8="1")
        if action == "layout":
            cache = (
                Path(os.environ["LOCALAPPDATA"])
                if os.name == "nt"
                else Path.home() / ".cache"
            )
            env["PLAYWRIGHT_BROWSERS_PATH"] = str(cache / "ms-playwright")
        proc = subprocess.run(
            [sys.executable, "-IB", str(RUNNER), action],
            cwd=tmp,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=22 if action == "layout" else 6,
        )
        if proc.returncode or len(proc.stdout) > 2048:
            raise RuntimeError("runner_failed")
        result = json.loads(proc.stdout)
        if type(result.get("ok")) is not bool:
            raise ValueError("runner_result")
        return result


def observe(project, code, name, *, registry_path=None):
    record = registry(registry_path).get(project)
    rights = record and record["roles"].get(code, [])
    if not rights or name not in (set(rights) & set(ACTIONS)) | {
        ACTIONS[x] for x in rights if x in ACTIONS
    }:
        raise PermissionError("station")
    kind = ACTIONS.get(name, name)
    source = record["sources"][kind]
    fresh(source["captured"], 86400)
    start = time.monotonic()
    data = source["data"]
    result = (
        execute(name, data)
        if name in ACTIONS
        else dict(
            ok=True,
            bytes=len(pack(data)),
            tests=sorted(x for x in rights if ACTIONS.get(x) == kind),
        )
    )
    fresh(source["captured"], 86400)
    return dict(
        result,
        source=kind,
        action=name,
        origin=source["origin"],
        revision=source["revision"],
        captured=source["captured"],
        sha256=source["sha256"],
        elapsed_ms=int(1000 * (time.monotonic() - start)),
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["seal"]:
        raw = sys.stdin.buffer.read(1048577)
        if len(raw) > 1048576:
            raise ValueError("registry_size")
        records = json.loads(raw, object_pairs_hook=unique)
        for project, record in records.items():
            validate(project, record, True)
        if len(pack(records)) >= 1048576:
            raise ValueError("registry_size")
        print(pack(records).decode())
    elif sys.argv[1:] == ["check"]:
        for project, record in registry().items():
            for source in record["sources"].values():
                fresh(source["captured"], 86400)
            print(project, sorted(record["roles"]))
    elif len(sys.argv) == 4 and sys.argv[1] == "probe":
        project, code = sys.argv[2:]
        required = registry()[project]["required"][code]
        results = [observe(project, code, x) for x in required]
        print(json.dumps(results))
        if not all(x["ok"] for x in results):
            raise SystemExit(1)
    else:
        raise SystemExit("seal | check | probe PROJECT CODE")
