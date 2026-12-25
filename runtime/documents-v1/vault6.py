"""Founder-only, append-only snapshots. Publication is a separate PostgreSQL decision."""

import io
import json
import logging
import os
from pathlib import Path
import pwd
import re
import socket
import struct
import subprocess
import tempfile

ROOT = Path("/srv/ai-office/document-store")
MAX_LINE = 4 * 1024 * 1024
KEY = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
NAME = re.compile(r"state\.json|[a-z0-9_-]{1,63}\.md")
SHA = re.compile(r"[a-f0-9]{40}")


class Rejected(Exception):
    pass


def check(ok, code="invalid_request"):
    if not ok:
        raise Rejected(code)


def unique(pairs):
    result = dict(pairs)
    check(len(pairs) == len(result), "duplicate_key")
    return result


def git(repo, *args, data=b"", actor="ai-vault"):
    cmd = [
        "/usr/bin/git",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.fsync=committed",
        "-c",
        "user.name=" + actor,
        "-c",
        "user.email=" + actor + "@localhost",
        *args,
    ]
    return subprocess.run(
        cmd,
        cwd=repo,
        input=data,
        capture_output=True,
        check=True,
        env={
            "PATH": "/usr/bin:/bin",
            "GIT_CONFIG_NOSYSTEM": "1",
            "HOME": "/nonexistent",
            "LC_ALL": "C",
        },
        timeout=12,
    ).stdout


def pinned(repo, commit):
    check(isinstance(commit, str) and SHA.fullmatch(commit), "invalid_commit")
    check((repo / "HEAD").is_file(), "not_found")
    try:
        actual = git(repo, "show-ref", "--hash", "--verify", "refs/vault/" + commit)
    except subprocess.CalledProcessError:
        raise Rejected("not_found") from None
    check(actual.strip() == commit.encode(), "invalid_reference")


def read_tree(repo, commit):
    entries = git(repo, "ls-tree", "-z", commit).split(b"\0")[:-1]
    names, ids = [], []
    for entry in entries:
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        name = name.decode("ascii")
        check(
            mode == b"100644" and kind == b"blob" and NAME.fullmatch(name), "bad_tree"
        )
        names.append(name)
        ids.append(oid)
    blobs = io.BytesIO(git(repo, "cat-file", "--batch", data=b"\n".join(ids) + b"\n"))
    files = {}
    for name, oid in zip(names, ids, strict=True):
        found, kind, size = blobs.readline().split()
        check(found == oid and kind == b"blob", "bad_blob")
        files[name] = blobs.read(int(size)).decode("utf-8")
        check(blobs.read(1) == b"\n", "short_read")
    return files


def save(repo, files, parent, actor, scope, stage):
    if parent is not None:
        pinned(repo, parent)
    if not (repo / "HEAD").exists():
        repo.mkdir(mode=0o700, exist_ok=True)
        git(repo, "init", "--bare", "--template=", "--object-format=sha1")
    names = sorted(files)
    paths = "".join(str(stage / name) + "\n" for name in names).encode()
    ids = git(
        repo, "hash-object", "-w", "--no-filters", "--stdin-paths", data=paths
    ).splitlines()
    entries = "".join(
        f"100644 blob {oid.decode()}\t{name}\n"
        for oid, name in zip(ids, names, strict=True)
    )
    tree = git(repo, "mktree", data=entries.encode()).strip().decode()
    parents = ["-p", parent] if parent else []
    commit = (
        git(repo, "commit-tree", tree, *parents, "-m", scope, actor=actor)
        .strip()
        .decode()
    )
    ref = "refs/vault/" + commit
    if not (repo / ref).exists():
        git(repo, "update-ref", ref, commit, "0" * 40)
    pinned(repo, commit)
    return commit


def handle(req, actor):
    check(type(req) is dict and req.get("op") in ("put", "get"))
    put = req["op"] == "put"
    check(
        req.keys()
        == {"env", "project", "doc", "op"}
        | ({"files", "parent"} if put else {"commit"})
    )
    keys = [req[k] for k in ("env", "project", "doc")]
    check(keys[0] in ("training", "office"))
    check(all(isinstance(key, str) and KEY.fullmatch(key) for key in keys))
    directory = ROOT.joinpath(*keys)
    repo = directory / "history.git"
    if put:
        files = req["files"]
        check(type(files) is dict and files, "invalid_files")
        check(
            all(NAME.fullmatch(k) and isinstance(v, str) for k, v in files.items()),
            "invalid_file",
        )
        if req["parent"] is not None:
            pinned(repo, req["parent"])
        directory.mkdir(parents=True, exist_ok=True)
    else:
        commit = req["commit"]
        pinned(repo, commit)
        files = read_tree(repo, commit)
        target = directory / commit
        if target.exists():
            check(
                {p.name for p in target.iterdir()} == set(files)
                and all(
                    (target / k).read_bytes() == v.encode() for k, v in files.items()
                ),
                "snapshot_mismatch",
            )
            return {"commit": commit, "path": str(target), "files": files}
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        stage = Path(tmp) / "snapshot"
        stage.mkdir()
        for name, value in files.items():
            (stage / name).write_bytes(value.encode())
        if put:
            commit = save(repo, files, req["parent"], actor, "/".join(keys), stage)
        target = directory / commit
        if not target.exists():
            stage.rename(target)
        check(
            {p.name for p in target.iterdir()} == set(files)
            and all((target / k).read_bytes() == v.encode() for k, v in files.items()),
            "snapshot_mismatch",
        )
    result = {"commit": commit, "path": str(target)}
    if not put:
        result["files"] = files
    return result


def process(conn):
    actor = "unknown"
    try:
        _, uid, _ = struct.unpack(
            "3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        actor = pwd.getpwuid(uid).pw_name
        check(actor in ("ai-first", "ai-second"), "access_denied")
        with conn.makefile("rb") as stream:
            line = stream.readline(MAX_LINE + 1)
        check(len(line) <= MAX_LINE and line.endswith(b"\n"), "invalid_line")
        req = json.loads(line.decode(), object_pairs_hook=unique)
        answer = handle(req, actor)
        logging.info("actor=%s op=%s commit=%s", actor, req["op"], answer["commit"])
    except Rejected as exc:
        answer = {"error": str(exc)}
    except (ValueError, RecursionError):
        answer = {"error": "invalid_data"}
    except Exception as exc:
        logging.error("actor=%s failure=%s", actor, type(exc).__name__)
        answer = {"error": "storage_error"}
    if "error" in answer:
        logging.warning("actor=%s refusal=%s", actor, answer["error"])
    conn.sendall(
        json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    )


def main():
    os.umask(0o027)
    logging.basicConfig(level=logging.INFO)
    check(
        os.environ.get("LISTEN_PID") == str(os.getpid())
        and os.environ.get("LISTEN_FDS") == "1"
    )
    with socket.socket(fileno=3) as listener:
        while True:
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(8)
                try:
                    process(conn)
                except OSError as exc:
                    logging.warning("connection=%s", type(exc).__name__)


if __name__ == "__main__":
    main()
