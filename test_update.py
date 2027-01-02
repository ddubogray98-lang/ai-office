"""Offline application-upgrade tests. No accounts, DB or services are modified."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, call

spec = importlib.util.spec_from_file_location(
    "updater", Path(__file__).with_name("update.py")
)
up = importlib.util.module_from_spec(spec)
spec.loader.exec_module(up)


select_pg = up.pg_major


class Upgrade(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        src = Path(temp.name)
        base = src / "machine"
        store = src / "backups"
        store.mkdir(mode=0o700)
        self.versions = {
            up.OPS + "ops.py": b"v = 1\n",
            **{name: b"original" for name in up.COMMANDS},
        }
        self.next = {
            **self.versions,
            up.OPS + "ops.py": b"v = 2\n",
            up.SKILLS + "office-go/SKILL.md": b"Go",
            up.OPS + "roles.json": b"{}",
        }
        for folder, items in [(base, self.versions), (src / "runtime", self.next)]:
            for name, data in items.items():
                p = folder / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
                p.chmod(0o755 if name in up.COMMANDS else 0o644)
        self.before = {
            n: hashlib.sha256(d).hexdigest() for n, d in self.versions.items()
        }
        self.after = {n: hashlib.sha256(d).hexdigest() for n, d in self.next.items()}
        (src / up.MANIFEST).write_text(
            json.dumps(
                dict(
                    source=up.NEW,
                    target=up.TARGET,
                    before=self.before,
                    preview=self.before,
                    after=self.after,
                )
            )
        )
        self.start(
            patch.object(
                up,
                "BASELINE_HASH",
                up.digest(json.dumps(self.before, sort_keys=True).encode()),
            )
        )
        self.start(
            patch.multiple(
                up,
                SRC=src,
                BASE=base,
                STORE=store,
                VERSION=base / ".office-version",
                STATE=base / ".office-transition",
            )
        )
        up.VERSION.write_text(up.NEW + "\n")
        self.start(patch.object(up, "idle"))
        self.init_flow = self.start(patch.object(up, "init_flow"))
        self.start(patch.object(up, "RC_HASH", up.BASELINE_HASH))
        self.workers = self.start(patch.object(up, "workers"))
        self.verify = self.start(patch.object(up, "verify"))
        self.start(patch.object(up, "pg_major", return_value="17"))
        self.start(patch.object(up, "dump_databases", side_effect=self.dumps))
        if os.name != "posix" or os.getuid() != 0:
            self.start(patch.object(up, "trusted", side_effect=self.checktype))
            self.start(patch.object(up, "permissions", side_effect=self.modes))
            self.start(patch.object(os, "chown", create=True))
            self.start(patch.object(up, "sync_dir"))
            if os.name != "posix":
                self.start(patch.object(os, "fchmod", create=True))
                self.start(
                    patch.object(
                        up,
                        "backup_directory",
                        side_effect=lambda v: Path(
                            tempfile.mkdtemp(prefix=f"office-{v}-", dir=store)
                        ),
                    )
                )
        else:
            self.start(
                patch.object(
                    up,
                    "permissions",
                    side_effect=lambda n: (0o755 if n in up.COMMANDS else 0o644, 0),
                )
            )

    def modes(self, name):
        return (
            0o666 if os.name != "posix" else (0o755 if name in up.COMMANDS else 0o644),
            up.BASE.stat().st_gid,
        )

    @staticmethod
    def checktype(path, directory=False):
        if path.is_symlink() or not (path.is_dir() if directory else path.is_file()):
            raise RuntimeError("Unsafe path")

    @staticmethod
    def dumps(folder, major):
        for db in up.DBS:
            (folder / (db + ".dump")).write_bytes(b"fixture")

    def start(self, p):
        self.addCleanup(p.stop)
        return p.start()

    def run_cmd(self, cmd):
        state = json.loads(up.STATE.read_bytes()) if up.STATE.exists() else {}
        up.upgrade(cmd, up.VERSION.read_text().strip(), state)

    def test_roundtrip(self):
        self.run_cmd("plan")
        self.assertFalse(up.STATE.exists())
        self.run_cmd("apply")
        self.assertEqual(up.VERSION.read_text().strip(), up.TARGET)
        self.run_cmd("apply")
        self.assertEqual(len(list(up.STORE.iterdir())), 1)
        self.assertEqual(self.workers.call_args_list, [call("stop"), call("start")])
        self.run_cmd("rollback")
        self.assertEqual(up.VERSION.read_text().strip(), up.NEW)
        up.inspect_release(self.before, self.after)

    def test_preview_upgrade(self):
        up.VERSION.write_text(up.PREVIEW + "\n")
        self.run_cmd("plan")
        self.init_flow.assert_not_called()
        self.run_cmd("apply")
        self.init_flow.assert_called_once()
        self.assertEqual(up.VERSION.read_text().strip(), up.TARGET)
        self.run_cmd("rollback")
        self.assertEqual(up.VERSION.read_text().strip(), up.PREVIEW)
        up.inspect_release(self.before, self.after)

    def test_migration_failure(self):
        self.init_flow.side_effect = RuntimeError("migration rejected")
        with self.assertRaisesRegex(RuntimeError, "migration rejected"):
            self.run_cmd("apply")
        self.assertEqual(up.VERSION.read_text().strip(), up.NEW)
        up.inspect_release(self.before, self.after)

    def test_verify_failure(self):
        self.verify.side_effect = [None, RuntimeError("post-check"), None]
        with self.assertRaisesRegex(RuntimeError, "post-check"):
            self.run_cmd("apply")
        up.inspect_release(self.before, self.after)
        self.assertEqual(json.loads(up.STATE.read_bytes())["phase"], "restored")

    def test_interrupted(self):
        folder = up.stage(self.before, self.after)
        up.record("applying", folder)
        up.install_file(up.OPS + "ops.py", b"v = 2\n")
        self.run_cmd("rollback")
        up.inspect_release(self.before, self.after)

    def test_tampered_snapshot(self):
        self.run_cmd("apply")
        folder = json.loads(up.STATE.read_bytes())["folder"]
        (up.STORE / folder / up.OPS / "ops.py").write_bytes(b"x")
        with self.assertRaisesRegex(RuntimeError, "Backup mismatch"):
            self.run_cmd("rollback")
        up.inspect_release(self.after, self.after)

    def test_local_changes(self):
        (up.BASE / up.OPS / "ops.py").write_bytes(b"local")
        with self.assertRaisesRegex(RuntimeError, "Unexpected installed"):
            self.run_cmd("apply")
        self.assertFalse(up.STATE.exists())

    def test_extras(self):
        (up.SRC / "runtime" / up.OPS / "extra.py").write_bytes(b"")
        with self.assertRaisesRegex(RuntimeError, "Unexpected file"):
            self.run_cmd("apply")
        self.assertFalse(up.STATE.exists())

    def test_tampered_source(self):
        (up.SRC / "runtime" / up.OPS / "ops.py").write_bytes(b"x")
        with self.assertRaisesRegex(RuntimeError, "Hash mismatch"):
            self.run_cmd("plan")

    def test_colliding_addition(self):
        (up.BASE / up.OPS / "roles.json").write_bytes(b"{}")
        with self.assertRaisesRegex(RuntimeError, "Unexpected installed"):
            self.run_cmd("apply")

    def test_path_escape(self):
        for bad in (
            "/tmp/x.py",
            "operations-v1/../test.py",
            "operations-v1//test.py",
            "operations-v1/.env",
            "operations-v1/xx\\bad.py",
            up.SKILLS + "go/x.py",
        ):
            with self.assertRaises(RuntimeError):
                up.validate_name(bad)

    def test_skill_metadata(self):
        up.validate_name(up.SKILLS + "office-go/agents/openai.yaml")
        with self.assertRaises(RuntimeError):
            up.validate_name(up.SKILLS + "office-go/agents/custom.yaml")

    def test_extras_survive_rollback(self):
        self.run_cmd("apply")
        extra = up.BASE / up.SKILLS / "office-go" / "personal.md"
        extra.write_bytes(b"personal note")
        self.run_cmd("rollback")
        self.assertEqual(extra.read_bytes(), b"personal note")

    def test_refuse_modified_rollback(self):
        self.run_cmd("apply")
        path = up.BASE / up.OPS / "roles.json"
        path.write_bytes(b"local change")
        with self.assertRaisesRegex(RuntimeError, "Unexpected installed"):
            self.run_cmd("rollback")
        self.assertEqual(path.read_bytes(), b"local change")

    def test_interrupted_while_stopping(self):
        folder = up.stage(self.before, self.after)
        up.record("stopping", folder)
        with patch.object(up, "install_file") as write:
            self.run_cmd("rollback")
            write.assert_not_called()
        self.workers.assert_called_once_with("start")
        up.inspect_release(self.before, self.after)

    def test_interrupted_restore_does_not_restart_workers(self):
        self.run_cmd("apply")
        self.workers.reset_mock()
        with patch.object(up, "install_file", side_effect=OSError("interruption")):
            with self.assertRaises(OSError):
                self.run_cmd("rollback")
        self.workers.assert_called_once_with("stop")
        self.assertEqual(json.loads(up.STATE.read_bytes())["phase"], "restoring")
        self.run_cmd("rollback")
        up.inspect_release(self.before, self.after)

    def test_pg_major(self):
        (up.BASE / "postgresql").mkdir()
        for os_id, version, pg in [
            ("debian", "13", "17"),
            ("ubuntu", "24.04", "16"),
            ("ubuntu", "26.04", "18"),
        ]:
            (up.BASE / "postgresql/PG_VERSION").write_text(pg)
            with patch.object(
                up.platform,
                "freedesktop_os_release",
                return_value=dict(ID=os_id, VERSION_ID=version),
            ):
                self.assertEqual(select_pg(), pg)


if __name__ == "__main__":
    unittest.main()
