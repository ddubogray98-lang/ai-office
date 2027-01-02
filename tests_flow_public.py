"""Offline tests of the public director, portfolio and fixed station checks."""

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
import shutil
import stat
from types import SimpleNamespace
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parent / "runtime" / "operations-v1"


class FlowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        for name in (
            "flow12",
            "portfolio13",
            "stations14",
            "bench12",
            "checks14",
            "demo14",
        ):
            shutil.copyfile(SOURCE / (name + ".py"), root / (name + ".py"))
        self.demo = runpy.run_path(str(root / "demo14.py"))
        self.api = runpy.run_path(str(root / "stations14.py"))
        self.record = self.api["validate"]("demo", self.demo["draft"](), True)
        (root / "products14.json").write_text("{}", encoding="utf-8")
        self.file = root / "example.json"
        self.file.write_bytes(self.api["pack"]({"demo": self.record}))
        (root / "ops.py").write_text(
            "USER='ai-first'\nstaff={'titles':{'04-01':'Analyst','04-07':'Reviewer'}}\n",
            encoding="utf-8",
        )
        with patch.dict(
            sys.modules, {"psycopg.types.json": type("Json", (), {"Jsonb": dict})}
        ):
            self.flow = runpy.run_path(str(root / "flow12.py"))
        self.portfolio = runpy.run_path(str(root / "portfolio13.py"))
        for module in (self.api, self.flow["bench"]["station"]):
            module["registry"].__globals__["installed"] = self.file.read_bytes
        self.now = datetime.now(timezone.utc)
        self.until = (self.now + timedelta(hours=1)).isoformat()
        self.step = dict(
            key="sum",
            code="04-07",
            task="Check sum",
            checks=["Show total"],
            needs=[],
            read=["statistics"],
        )
        self.plan = dict(
            project="demo",
            label="pilot",
            goal="Sum",
            basis="Example",
            until=self.until,
            steps=[self.step],
        )

    def test_registry_permissions(self):
        trusted = self.api["trusted"]
        info = dict(st_uid=0, st_gid=10, st_mode=stat.S_IFREG | 0o640, st_nlink=1)
        trusted(SimpleNamespace(**info), 10)
        trusted(SimpleNamespace(**dict(info, st_mode=stat.S_IFDIR | 0o750)), 10, True)
        for change in (
            dict(st_uid=12),
            dict(st_gid=20),
            dict(st_nlink=2),
            dict(st_mode=stat.S_IFREG | 0o660),
            dict(st_mode=stat.S_IFLNK | 0o640),
        ):
            with self.assertRaises(PermissionError):
                trusted(SimpleNamespace(**dict(info, **change)), 10)
        registry = self.api["registry"]
        with patch.dict(registry.__globals__, {"installed": lambda: None}):
            self.assertEqual(registry(), {})
            self.api["TEMPLATE"].write_bytes(self.file.read_bytes())
            with self.assertRaises(ValueError):
                registry()

    def test_director(self):
        validate = self.flow["validate"]
        self.assertEqual(validate(self.plan), self.plan)
        for changes in (
            dict(needs=["sum"]),
            dict(read=["syntax"]),
            dict(code="04-02"),
            dict(compute="python"),
        ):
            with self.assertRaises(ValueError):
                validate(dict(self.plan, steps=[dict(self.step, **changes)]))

    def test_portfolio(self):
        criteria = [dict(source="statistics", field="total", min=15, max=15)]
        stage = dict(
            step=self.step, criteria=criteria, until=self.until, alternates=["04-01"]
        )
        book = dict(
            project="demo", revision="v1", goal="Sum", basis="Demo", stages=[stage]
        )
        director = self.portfolio["Director"](None, self.flow)
        self.assertEqual(director.check(book)["label"], "@13/book/v1")
        self.assertEqual(director.plan(book, stage, {}, 1)["steps"][0]["code"], "04-01")
        job = dict(result=dict(marks=["ok"], observed=dict(statistics={"total": 15})))
        measure = self.portfolio["measure"]
        args = (self.step, criteria, job, self.now)
        self.assertEqual(measure(*args, self.now.isoformat()), {"statistics.total": 15})
        with self.assertRaises(ValueError):
            measure(*args, (self.now - timedelta(hours=1)).isoformat())
        job["result"]["observed"]["statistics"]["total"] = 14
        with self.assertRaises(ValueError):
            measure(*args, self.now.isoformat())

    def test_stations(self):
        self.assertEqual(len(self.demo["verify"]()), 8)
        with self.assertRaises(PermissionError):
            self.api["observe"]("demo", "04-07", "syntax")
        self.record["sources"]["series"]["data"][0] += 1
        self.file.write_bytes(self.api["pack"]({"demo": self.record}))
        with self.assertRaisesRegex(ValueError, "provenance"):
            self.api["registry"]()
        self.file.write_text('{"demo": {}, "demo": {}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate_key"):
            self.api["registry"]()

    def test_workbench(self):
        events = []
        plan = self.plan

        class Queue:
            def execute(self, query, params):
                if "insert into flow12.events" in query:
                    events.append(json.loads(params[1]))
                else:
                    assert "from flow12.runs" in query
                return self

            def fetchone(self):
                return (
                    "demo",
                    {"sum": dict(id="job", assignee="04-07", state="work")},
                    "active",
                    plan,
                )

        meta = dict(
            run="run", step="sum", research=False, read=["statistics"], compute=None
        )
        spec = dict(
            code="04-07", due=self.until, project="demo", data={"office_flow": meta}
        )
        job = dict(spec=spec, project="demo", id="job", attempt=1)
        bench = self.flow["bench"]
        observed = asyncio.run(bench["workbench"](Queue(), job, {}, None))
        self.assertEqual([x["action"] for x in events], ["statistics", "station14"])
        self.assertEqual(observed["statistics"]["total"], 15)
        self.assertTrue(observed["station14"]["ok"])
        bench["revalidate14"](job, {"observed": observed})
        changed = deepcopy(observed)
        changed["statistics"]["total"] = 999
        with self.assertRaises(PermissionError):
            bench["revalidate14"](job, {"observed": changed})


if __name__ == "__main__":
    unittest.main()
