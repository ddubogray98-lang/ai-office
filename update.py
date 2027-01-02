"""Guarded public application updates. Rollback preserves additive flow data."""

import argparse
import hashlib
import re
import sys
import json
import os
import platform
import runpy
import shutil
import stat
import subprocess
import tempfile
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent
BASE = Path("/srv/ai-office")
STORE = Path("/var/backups/ai-office")
VERSION = BASE / ".office-version"
STATE = BASE / ".office-transition"
OLD, NEW = "1.0.0", "1.1.0"
FILES = ("launch-v1/worker.py", "departments-v1/specialist.py")
DBS = ("ai_office", "office_training", "office_ops_v1")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def trusted(path, directory=False):
    st = path.lstat()
    right_type = stat.S_ISDIR if directory else stat.S_ISREG
    require(
        right_type(st.st_mode) and not st.st_uid and not st.st_mode & 0o022,
        "Unsafe owner, type or permissions: " + str(path),
    )


def atomic(path, content, mode=0o644, gid=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(content)
        out.flush()
        if gid:
            os.fchown(out.fileno(), 0, gid)
        os.fchmod(out.fileno(), mode)
        os.fsync(out.fileno())
    os.replace(out.name, path)
    sync_dir(path.parent)


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def expected(name, version):
    template = (SRC / "runtime" / name).read_text()
    if version == OLD:
        dynamic = ' f"/opt/venv/lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages"'
        require(template.count(dynamic) == 1, "Missing worker migration")
        template = template.replace(dynamic, '"/opt/venv/lib/python3.13/site-packages"')
    return runpy.run_path(str(SRC / "setup.py"))["render_worker"](template).encode()


def inspect_files(versions):
    for name in FILES:
        path = BASE / name
        trusted(path.parent, True)
        trusted(path)
        require(
            stat.S_IMODE(path.stat().st_mode) == 0o644 and path.stat().st_gid == 0,
            f"Local permissions differ: {path}",
        )
        require(
            path.read_bytes() in [expected(name, v) for v in versions],
            f"Local changes in {path}. Compare manually. No overwrite.",
        )


def idle():
    report = subprocess.check_output(
        ["runuser", "-u", "ai-first", "--", BASE / "operations-v1/office", "report"],
        cwd="/",
        timeout=30,
    )
    states = json.loads(report)["states"] or {}
    require(not any(states.get(k) for k in ("running", "queued")), "Queue is busy")
    if Path("/run/systemd/system").is_dir():
        jobs = subprocess.check_output(
            [
                "systemctl",
                "list-units",
                "office-ai-*@*.service",
                "--state=activating,active,deactivating",
                "--no-legend",
                "--plain",
            ],
            text=True,
            timeout=15,
        )
        require(not jobs.strip(), "Isolated worker still running")
    else:
        require(Path("/.dockerenv").is_file(), "Expected systemd")


def verify():
    args = ["bash", "verify.sh"]
    if not Path("/run/systemd/system").is_dir():
        args.append("container-test")
    subprocess.run(args, cwd=SRC, check=True, timeout=240)


def backup_directory(version):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    trusted(STORE, True)
    require(not STORE.stat().st_mode & 0o077, "Backup directory is not private")
    out = Path(tempfile.mkdtemp(prefix=f"office-{version}-", dir=STORE))
    print("Backup:", out, flush=True)
    return out


def snapshot():
    out = backup_directory(OLD)
    for name in FILES:
        data = (BASE / name).read_bytes()
        dest = out / Path(name).name
        atomic(dest, data, 0o600)
        require(dest.read_bytes() == expected(name, OLD), "Backup mismatch")
    dump_databases(out, "17")
    require(len(list(out.iterdir())) == len(FILES) + len(DBS), "Backup count mismatch")
    return out.name


def dump_databases(out, major):
    pg = Path("/usr/lib/postgresql") / major / "bin"
    for db in DBS:
        dump = out / (db + ".dump")
        with dump.open("xb") as file:
            subprocess.run(
                [
                    "runuser",
                    "-u",
                    "ai-pg",
                    "--",
                    "env",
                    "-i",
                    "LC_ALL=C.UTF-8",
                    pg / "pg_dump",
                    "-w",
                    "-Fc",
                    "-h",
                    "/run/ai-office-db",
                    "-p",
                    "55439",
                    "-d",
                    db,
                ],
                stdout=file,
                cwd="/",
                check=True,
            )
            file.flush()
            os.fsync(file.fileno())
        subprocess.run([pg / "pg_restore", "--file=/dev/null", dump], check=True)
        require(dump.stat().st_size > 0, "Empty backup")


def record(phase, folder):
    atomic(STATE, json.dumps(dict(phase=phase, folder=folder)).encode(), 0o600)


def restore(folder):
    require(
        folder.startswith("office-1.0.0-") and Path(folder).name == folder,
        "Invalid backup",
    )
    trusted(STORE, True)
    trusted(STORE / folder, True)
    copies = {}
    for name in FILES:
        path = STORE / folder / Path(name).name
        trusted(path)
        copies[name] = path.read_bytes()
        require(copies[name] == expected(name, OLD), "Backup no longer matches")
    inspect_files((NEW, OLD))
    record("restoring", folder)
    for name, data in copies.items():
        atomic(BASE / name, data)
    if VERSION.exists():
        VERSION.unlink()
    inspect_files((OLD,))
    record("restored", folder)
    print("Restored 1.0.0 application files. Databases unchanged.", flush=True)


PREVIEW = "2.0.0"
TARGET = "2.1.0"
BASELINE = "ecaf81e1c493de27543d7416a19935f365b63bf3"
RC_COMMIT = "ee52411efeb769606b0698213c09850d64ea4cd5"
OPS = "operations-v1/"
SKILLS = "Компания/.agents/skills/"
ROOTS = (OPS, SKILLS, "hooks-v1/")
COMMANDS = {OPS + name for name in ("office", "staff", "office-chat", "office-models")}
FLOW = OPS + "office-flow"
FLOW_SQL = OPS + "flow12.sql"
SERVICES = ("office-background@ai-first.service", "office-background@ai-second.service")
MANIFEST = "release-files.json"
BASELINE_HASH = "71cddd5c7132431d1376c6c3a922927a2c9a49f79045da7c82f2ea83f877589c"
RC_HASH = "e0d78861a84db269e2725d1eb51bfc7342120024192e839a04229dad0c9d99d1"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate_name(name):
    parts = name.split("/")
    require(
        name.startswith(ROOTS)
        and "\\" not in name
        and all(
            part and not part.startswith(".")
            for part in name.removeprefix(SKILLS).split("/")
        )
        and not any(ord(ch) < 32 for ch in name),
        "Unsafe release path: " + name,
    )
    require(
        name in COMMANDS or name in (FLOW, FLOW_SQL)
        or Path(name).suffix
        in (".json", ".py", ".md", ".csv", ".txt", ".yaml", ".service", ".timer"),
        "Unsupported file: " + name,
    )
    if name.endswith(".yaml"):
        require(
            name.startswith(SKILLS)
            and len(parts) == 6
            and parts[-2:] == ["agents", "openai.yaml"],
            "Unexpected YAML: " + name,
        )
    if name.startswith(SKILLS):
        require(
            len(parts) >= 5
            and Path(name).suffix in (".md", ".json", ".csv", ".txt", ".yaml"),
            "Unsupported skill file: " + name,
        )


def git_inventory(reference=None):
    roots = ["runtime/" + tree for tree in ROOTS]
    args = ["ls-tree", "-r", reference] if reference else ["ls-files", "-s"]
    records = subprocess.check_output(["git", *args, "-z", "--", *roots], cwd=SRC)
    result = {}
    for entry in records.split(b"\0"):
        if not entry:
            continue
        meta, raw = entry.split(b"\t", 1)
        mode, middle, last = meta.decode().split()
        require(
            mode in ("100644", "100755") and (reference or last == "0"),
            "Invalid Git mode or unresolved merge",
        )
        name = raw.decode().removeprefix("runtime/")
        validate_name(name)
        oid = last if reference else middle
        blob = subprocess.check_output(["git", "cat-file", "blob", oid], cwd=SRC)
        result[name] = digest(blob)
    return result


def generate():
    before, after = git_inventory(BASELINE), git_inventory()
    data = {"source": NEW, "target": TARGET, "before": before, "after": after,
            "preview": git_inventory(RC_COMMIT)}
    for version in (NEW, PREVIEW):
        validate(data, version)
    sys.stdout.buffer.write(
        (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    )


def read_tree(path, name):
    """Reject symlinks in every existing component. None denotes a missing file."""
    validate_name(name)
    current = path
    for part in name.split("/")[:-1]:
        current /= part
        if not os.path.lexists(current):
            return None
        trusted(current, True)
    file = path / name
    if not os.path.lexists(file):
        return None
    trusted(file)
    return file.read_bytes()


def validate(data, version=NEW):
    require(version in (NEW, PREVIEW), "Unsupported source")
    before = data["preview"] if version == PREVIEW else data["before"]
    after = data["after"]
    require(
        data["source"] == NEW
        and data["target"] == TARGET
        and COMMANDS <= before.keys() <= after.keys(),
        "Invalid release manifest",
    )
    require(
        digest(json.dumps(before, sort_keys=True).encode())
        == (RC_HASH if version == PREVIEW else BASELINE_HASH),
        "Unknown file set for " + version,
    )
    for table in (before, after):
        for name, value in table.items():
            validate_name(name)
            require(re.fullmatch("[0-9a-f]{64}", value), "Invalid digest")
    for name in after:
        if name.endswith((".service", ".timer")):
            require(
                before.get(name) == after[name],
                "System unit changes need a separate migration",
            )
    return before, after


def release(version=NEW):
    manifest = json.loads((SRC / MANIFEST).read_bytes())
    before, after = validate(manifest, version)
    runtime = SRC / "runtime"
    found = set()
    for tree in ROOTS:
        for path in (runtime / tree).rglob("*"):
            require(not path.is_symlink(), "Symlink in release: " + str(path))
            if not path.is_dir():
                name = path.relative_to(runtime).as_posix()
                require(path.is_file() and name in after, "Unexpected file: " + name)
                found.add(name)
    require(found == set(after), "Incomplete release")
    for name, expected_sha in after.items():
        path = runtime / name
        require(
            not any(p.is_symlink() for p in (path, *path.parents)), "Symlink in package"
        )
        body = path.read_bytes()
        require(digest(body) == expected_sha, "Hash mismatch: " + name)
        if name.endswith(".py"):
            compile(body, name, "exec")
        if name.endswith(".json"):
            json.loads(body)
    return before, after


def inspect_release(before, after, *, mixed=False):
    for name in after:
        data = read_tree(BASE, name)
        current = digest(data) if data is not None else None
        require(
            current == before.get(name) or (mixed and current == after[name]),
            "Unexpected installed content: " + name,
        )
        if data is not None:
            st = (BASE / name).stat()
            mode, gid = permissions(name)
            require(
                stat.S_IMODE(st.st_mode) == mode and st.st_gid == gid,
                "Unexpected permissions: " + name,
            )


def permissions(name):
    if name.startswith(SKILLS):
        import grp

        return 0o640, grp.getgrnam("ai-docs").gr_gid
    return (0o755 if name in COMMANDS or name == FLOW else 0o644), 0


def install_file(name, body):
    mode, gid = permissions(name)
    current = BASE
    for part in name.split("/")[:-1]:
        current /= part
        if not os.path.lexists(current):
            current.mkdir(mode=0o700)
            os.chown(current, 0, gid)
            current.chmod(0o750 if gid else 0o755)
            sync_dir(current.parent)
        trusted(current, True)
    atomic(BASE / name, body, mode, gid)


def pg_major():
    osinfo = platform.freedesktop_os_release()
    major = {
        ("debian", "13"): "17",
        ("ubuntu", "24.04"): "16",
        ("ubuntu", "26.04"): "18",
    }.get((osinfo["ID"], osinfo["VERSION_ID"]))
    require(
        major and (BASE / "postgresql/PG_VERSION").read_text().strip() == major,
        "Unsupported OS or PostgreSQL version",
    )
    return major


def stage(before, after, version=NEW):
    out = backup_directory(version)
    for name, expected_sha in before.items():
        dest = out / name
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic(dest, read_tree(BASE, name), 0o600)
        require(digest(dest.read_bytes()) == expected_sha, "Backup mismatch: " + name)
    atomic(out / MANIFEST, (SRC / MANIFEST).read_bytes(), 0o600)
    dump_databases(out, pg_major())
    require(
        sum(p.is_file() for p in out.rglob("*")) == len(before) + len(DBS) + 1,
        "Backup count mismatch",
    )
    sync_dir(out)
    sync_dir(STORE)
    return out.name


def workers(action):
    if Path("/run/systemd/system").is_dir():
        subprocess.run(["systemctl", action, *SERVICES], check=True, timeout=100)


def source_version(folder):
    require(
        folder.startswith((f"office-{NEW}-", f"office-{PREVIEW}-"))
        and Path(folder).name == folder,
        "Invalid backup",
    )
    return folder.split("-")[1]


def recovery_data(folder):
    version = source_version(folder)
    out = STORE / folder
    trusted(STORE, True)
    trusted(out, True)
    trusted(out / MANIFEST)
    before, after = validate(json.loads((out / MANIFEST).read_bytes()), version)
    copies = {}
    for name, sha in before.items():
        body = read_tree(out, name)
        require(body is not None and digest(body) == sha, "Backup mismatch: " + name)
        copies[name] = body
    inspect_release(before, after, mixed=True)
    return before, after, copies


def restore_release(folder):
    before, after, copies = recovery_data(folder)
    record("restoring", folder)
    for name, body in copies.items():
        if before[name] != after[name]:
            install_file(name, body)
    for name in after.keys() - before.keys():
        file = BASE / name
        if os.path.lexists(file):
            require(
                digest(read_tree(BASE, name)) == after[name], "Local changes: " + name
            )
            file.unlink()
            sync_dir(file.parent)
    version = source_version(folder)
    atomic(VERSION, (version + "\n").encode())
    inspect_release(before, after)
    workers("start")
    verify()
    record("restored", folder)
    print("Restored", version, "application files. Additive database changes retained.")


def init_flow():
    subprocess.run(["bash", SRC / "database.sh", "flow-init"], cwd=SRC, check=True, timeout=90)


def upgrade(cmd, version, state):
    if cmd == "rollback":
        require(
            state.get("phase") in ("stopping", "applying", "restoring", "applied"),
            "No 2.1 update to roll back",
        )
        folder = state["folder"]
        before, after, _ = recovery_data(folder)
        if state["phase"] == "stopping":
            inspect_release(before, after)
            workers("start")
            verify()
            record("restored", folder)
            return
        if state["phase"] == "applied":
            inspect_release(after, after)
            idle()
        record("restoring", folder)
        workers("stop")
        restore_release(folder)
        return
    before, after = release(NEW if version == TARGET else version)
    if version == TARGET:
        inspect_release(after, after)
        print("Already current. No files changed.")
        return
    pg_major()
    inspect_release(before, after)
    idle()
    changed = [name for name in after if before.get(name) != after[name]]
    print("Upgrade", version, "to", TARGET, "Backup under", STORE)
    print("Restart both workers. Add flow12 schema and roster entry 05-08. Rollback retains data.")
    for name in changed:
        print("Replace" if name in before else "Add", name)
    if cmd == "plan":
        return
    verify()
    folder = stage(before, after, version)
    needed = sum((SRC / "runtime" / name).stat().st_size for name in changed)
    require(
        shutil.disk_usage(BASE).free >= needed + 16 * 1024 * 1024, "Not enough space"
    )
    idle()
    record("stopping", folder)
    try:
        workers("stop")
        idle()
        inspect_release(before, after)
        record("applying", folder)
    except BaseException:
        workers("start")
        record("restored", folder)
        raise
    try:
        for name in changed:
            body = (SRC / "runtime" / name).read_bytes()
            require(digest(body) == after[name], "Release changed: " + name)
            install_file(name, body)
        inspect_release(after, after)
        init_flow()
        atomic(VERSION, (TARGET + "\n").encode())
        workers("start")
        verify()
        record("applied", folder)
    except BaseException:
        workers("stop")
        restore_release(folder)
        raise
    print("Updated to", TARGET)


def transition(cmd):
    import fcntl

    trusted(BASE, True)
    trusted(BASE / ".office-ready")
    with (BASE / ".office-ready").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for marker in (VERSION, STATE):
            if os.path.lexists(marker):
                trusted(marker)
        version = VERSION.read_text().strip() if VERSION.exists() else OLD
        require(version in (TARGET, PREVIEW, NEW, OLD), "No upgrade path from " + version)
        print(f"Installed {version}, package {TARGET}", flush=True)
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        require(
            state.get("phase")
            in (None, "stopping", "applying", "restoring", "applied", "restored"),
            "Unrecognized update state",
        )
        pending = state.get("phase") in ("stopping", "applying", "restoring")
        if pending and cmd != "rollback":
            raise RuntimeError("Interrupted update. Run rollback from this release.")
        legacy_rollback = cmd == "rollback" and state.get("folder", "").startswith(
            "office-1.0.0-"
        )
        if version in (TARGET, PREVIEW) or (version == NEW and not legacy_rollback):
            return upgrade(cmd, version, state)
        if cmd == "rollback":
            require(
                pending or (version == NEW and state.get("phase") == "applied"),
                "No update to roll back on this machine",
            )
            idle()
            require(
                shutil.disk_usage(BASE).free >= 16 * 1024 * 1024,
                "Free space before rollback",
            )
            restore(state["folder"])
            verify()
            return
        osinfo = platform.freedesktop_os_release()
        require(
            osinfo["ID"] == "debian"
            and osinfo["VERSION_ID"] == "13"
            and (BASE / "postgresql/PG_VERSION").read_text().strip() == "17",
            "Only the public Debian 13 / PostgreSQL 17 release 1.0.0 can be upgraded",
        )
        inspect_files((OLD,))
        idle()
        print(
            "Replace only:",
            *FILES,
            "and .office-version. No migrations or service restarts.",
        )
        if cmd == "plan":
            return
        verify()
        folder = snapshot()
        idle()
        inspect_files((OLD,))
        require(
            shutil.disk_usage(BASE).free >= 16 * 1024 * 1024,
            "Not enough space for rollback",
        )
        record("applying", folder)
        try:
            for name in FILES:
                data = expected(name, NEW)
                compile(data, name, "exec")
                atomic(BASE / name, data)
            inspect_files((NEW,))
            verify()
            atomic(VERSION, (NEW + "\n").encode())
            record("applied", folder)
        except BaseException:
            restore(folder)
            raise
        print("Updated to", NEW, "Run plan and apply again to upgrade to", TARGET)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command",
        choices=["plan", "apply", "rollback", "check", "manifest", "validate"],
    )
    command = parser.parse_args().command
    if command == "manifest":
        generate()
    elif command == "validate":
        validate(json.loads((SRC / MANIFEST).read_bytes()), PREVIEW)
        release()
        print("Verified package contents", TARGET)
    elif command == "check":
        url = "https://api.github.com/repos/ddubogray98-lang/ai-office/releases/latest"
        with urllib.request.urlopen(url, timeout=15) as response:
            print("Latest GitHub release:", json.load(response)["tag_name"])
    else:
        require(os.geteuid() == 0, "Run with sudo")
        os.umask(0o077)
        transition(command)
