"""Replay the checkpoint queue without an Office account or a model."""

import io
import json
import runpy
import sqlite3
import sys
import unittest
import uuid
from contextlib import closing, nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SOURCE = Path(__file__).parent / "runtime" / "operations-v1" / "flow12.py"


class MissingPassport(Exception):
    sqlstate = "23503"


class Queue:
    def __init__(self, db):
        self.db = db
        db.executescript("""
            attach database ':memory:' as flow12;
            create table flow12.runs(id text primary key, project text, owner text);
            create table flow12.events(seq integer primary key, id text,
                                       info text, actor text default 'ai-first');
        """)

    def execute(self, query, args=()):
        if args:
            rid, info = args
            return self.db.execute(
                query.replace("%s", "?"), (str(rid), json.dumps(info))
            )
        rows = self.db.execute(query.replace("current_user", "'ai-first'"))
        items = [(seq, uuid.UUID(rid), project, state) for seq, rid, project, state in rows]
        return SimpleNamespace(fetchall=lambda: items)


class Memory:
    def __init__(self):
        self.missing = {"broken"}
        self.ids = []
        self.writes = set()

    def execute(self, query, args):
        key, project = args[:2]
        self.ids.append(key)
        if project in self.missing:
            raise MissingPassport()
        self.writes.add(key)
        return SimpleNamespace(fetchone=lambda: (len(self.writes),))


class FlowMemory(unittest.TestCase):
    def test_retry_rotates_and_replays_original_id(self):
        memory = Memory()
        modules = {
            "psycopg.types.json": SimpleNamespace(Jsonb=dict),
            "psycopg": SimpleNamespace(
                connect=lambda **kw: nullcontext(memory), Error=MissingPassport
            ),
        }
        run = runpy.run_path
        with patch.dict(sys.modules, modules), closing(sqlite3.connect(":memory:")) as db:
            with patch.object(runpy, "run_path", return_value={"USER": "ai-first", "staff": {"titles": {}}}):
                flow = run(str(SOURCE))
            queue = Queue(db)
            for project, owner, count in (
                ("other", "ai-second", 1), ("broken", "ai-first", 4), ("ready", "ai-first", 1)
            ):
                rid = uuid.uuid4()
                db.execute("insert into flow12.runs values (?,?,?)", (str(rid), project, owner))
                for _ in range(count):
                    flow["log"](queue, rid, event="transition", state="complete")
            with redirect_stdout(io.StringIO()):
                flow["publish"](queue)
                self.assertEqual(len(memory.ids), 4)
                self.assertFalse(memory.writes)
                flow["publish"](queue)
                self.assertEqual(len(memory.writes), 1)
                self.assertEqual(len(memory.ids), 8)
                memory.missing.clear()
                flow["publish"](queue)
                self.assertEqual(set(memory.ids[:4]), set(memory.ids[8:]))
                self.assertEqual(len(memory.writes), 5)
                flow["publish"](queue)
                self.assertEqual(len(memory.ids), 12)


if __name__ == "__main__":
    unittest.main()
