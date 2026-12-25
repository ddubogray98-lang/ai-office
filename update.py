"""Allowlisted application-only update from the public 1.0.0 release."""
import argparse
import fcntl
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
render = runpy.run_path(str(SRC / "setup.py"))["render_worker"]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def trusted(path, directory=False):
    st = path.lstat()
    right_type = stat.S_ISDIR if directory else stat.S_ISREG
    require(right_type(st.st_mode) and not st.st_uid and not st.st_mode & 0o022,
            "Unsafe owner, type or permissions: " + str(path))


def atomic(path, content, mode=0o644):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(content)
        out.flush()
        os.fchmod(out.fileno(), mode)
        os.fsync(out.fileno())
    os.replace(out.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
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
    return render(template).encode()


def inspect_files(versions):
    for name in FILES:
        path = BASE / name
        trusted(path.parent, True)
        trusted(path)
        require(stat.S_IMODE(path.stat().st_mode) == 0o644 and path.stat().st_gid == 0,
                f"Local permissions differ: {path}")
        require(path.read_bytes() in [expected(name, v) for v in versions],
                f"Local changes in {path}. Compare manually. No overwrite.")


def idle():
    report = subprocess.check_output(
        ["runuser", "-u", "ai-first", "--", BASE / "operations-v1/office", "report"],
        cwd="/", timeout=30)
    states = json.loads(report)["states"] or {}
    require(not any(states.get(k) for k in ("running", "queued")), "Queue is busy")
    if Path("/run/systemd/system").is_dir():
        jobs = subprocess.check_output(
            ["systemctl", "list-units", "office-ai-*@*.service", "--state=activating,active,deactivating",
             "--no-legend", "--plain"], text=True, timeout=15)
        require(not jobs.strip(), "Isolated worker still running")
    else:
        require(Path("/.dockerenv").is_file(), "Expected systemd")


def verify():
    args = ["bash", "verify.sh"]
    if not Path("/run/systemd/system").is_dir():
        args.append("container-test")
    subprocess.run(args, cwd=SRC, check=True, timeout=240)


def snapshot():
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    trusted(STORE, True)
    require(not STORE.stat().st_mode & 0o077, "Backup directory is not private")
    out = Path(tempfile.mkdtemp(prefix="office-1.0.0-", dir=STORE))
    print("Backup:", out, flush=True)
    for name in FILES:
        data = (BASE/name).read_bytes()
        dest = out / Path(name).name
        atomic(dest, data, 0o600)
        require(dest.read_bytes() == expected(name, OLD), "Backup mismatch")
    pg = Path("/usr/lib/postgresql/17/bin")
    for db in DBS:
        dump = out / (db + ".dump")
        with dump.open("xb") as file:
            subprocess.run(["runuser", "-u", "ai-pg", "--", "env", "-i", "LC_ALL=C.UTF-8",
                            pg / "pg_dump", "-w", "-Fc", "-h", "/run/ai-office-db",
                            "-p", "55439", "-d", db], stdout=file, cwd="/", check=True)
            file.flush()
            os.fsync(file.fileno())
        subprocess.run([pg / "pg_restore", "--file=/dev/null", dump], check=True)
        require(dump.stat().st_size > 0, "Empty backup")
    require(len(list(out.iterdir())) == len(FILES)+len(DBS), "Backup count mismatch")
    return out.name


def record(phase, folder):
    atomic(STATE, json.dumps(dict(phase=phase, folder=folder)).encode(), 0o600)


def restore(folder):
    require(folder.startswith("office-1.0.0-") and Path(folder).name == folder, "Invalid backup")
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


def transition(cmd):
    trusted(BASE, True)
    trusted(BASE / ".office-ready")
    with (BASE / ".office-ready").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for marker in (VERSION, STATE):
            if os.path.lexists(marker):
                trusted(marker)
        version = VERSION.read_text().strip() if VERSION.exists() else OLD
        require(version in (NEW, OLD), "No upgrade path from " + version)
        print(f"Installed {version}, package {NEW}", flush=True)
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        require(state.get("phase") in (None,"applying","restoring","applied","restored"),
                "Unrecognized update state")
        pending = state.get("phase") in ("applying", "restoring")
        if pending and cmd != "rollback":
            raise RuntimeError("Interrupted update. Run rollback from this release.")
        if cmd == "rollback":
            require(pending or (version == NEW and state.get("phase") == "applied"),
                    "No update to roll back on this machine")
            idle()
            require(shutil.disk_usage(BASE).free >= 16*1024*1024, "Free space before rollback")
            restore(state["folder"])
            verify()
            return
        if version == NEW:
            inspect_files((NEW,))
            print("Already current. No files changed.")
            return
        osinfo = platform.freedesktop_os_release()
        require(osinfo["ID"] == "debian" and osinfo["VERSION_ID"] == "13"
                and (BASE / "postgresql/PG_VERSION").read_text().strip() == "17",
                "Only the public Debian 13 / PostgreSQL 17 release 1.0.0 can be upgraded")
        inspect_files((OLD,))
        idle()
        print("Replace only:", *FILES, "and .office-version. No migrations or service restarts.")
        if cmd == "plan":
            return
        verify()
        folder = snapshot()
        idle()
        inspect_files((OLD,))
        require(shutil.disk_usage(BASE).free >= 16*1024*1024, "Not enough space for rollback")
        record("applying", folder)
        try:
            for name in FILES:
                data = expected(name, NEW)
                compile(data, name, "exec")
                atomic(BASE / name, data)
            inspect_files((NEW,))
            verify()
            atomic(VERSION, (NEW+"\n").encode())
            record("applied", folder)
        except BaseException:
            restore(folder)
            raise
        print("Updated to", NEW)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["plan", "apply", "rollback", "check"])
    command = parser.parse_args().command
    if command == "check":
        url = "https://api.github.com/repos/ddubogray98-lang/ai-office/releases/latest"
        with urllib.request.urlopen(url, timeout=15) as response:
            print("Latest GitHub release:", json.load(response)["tag_name"])
    else:
        require(os.geteuid() == 0, "Run with sudo")
        os.umask(0o077)
        transition(command)
