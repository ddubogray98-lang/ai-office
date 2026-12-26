"""Offline contract tests. No database driver, accounts, model or network."""

from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import runpy
import unittest
import uuid

HERE = Path(__file__).resolve().parent
manage = runpy.run_path(str(HERE / "management.py"))["manage"]
v = runpy.run_path(str(HERE / "verify_blocks.py"))
profiles = json.loads((HERE / "profiles.json").read_bytes())
FIRST, SECOND = "ai-first", "ai-second"


def plan(dept="04"):
    return v["PLAN"](
        dict(
            v["BASE"],
            blocks=v["BLOCKS"]
            if dept == "04"
            else dict(v["BLOCKS"], leader=dept, code=dept + "-01"),
        ),
        profiles,
        "2482e4e",
    )


class Queue:
    def __init__(self, jobs):
        self.rows = {}
        self.events = []
        self.user = FIRST
        for spec in jobs:
            self.submit(spec)
            self.rows[spec["id"]]["state"] = "accepted"
        self.rows[jobs[-1]["id"]]["state"] = "review"

    def submit(self, spec):
        key = spec["id"]
        if key in self.rows:
            if self.rows[key]["spec"] != spec or self.rows[key]["owner"] != self.user:
                raise ValueError("id_conflict")
            return
        assert all(self.rows[d]["project"] == spec["project"] for d in spec["depends"])
        self.rows[key] = dict(
            id=key,
            owner=self.user,
            project=spec["project"],
            spec=deepcopy(spec),
            depends=list(spec["depends"]),
            state="queued",
            attempt=0,
            feedback="",
            returns=0,
            code=spec["code"],
        )

    @contextmanager
    def transaction(self):
        before = deepcopy((self.rows, self.events))
        try:
            yield
        except Exception:
            self.rows, self.events = before
            raise

    def execute(self, sql):
        assert sql == "SELECT pg_advisory_xact_lock(7208,1)"

    def call(self, op, arg):
        if op == "list":
            return dict(items=list(self.rows.values())[:200])
        key = arg["id"]
        if op == "get":
            return deepcopy(self.rows[key])
        if op == "history":
            return dict(items=[x for x in self.events if x["id"] == key])
        if op == "submit":
            return self.submit(arg)
        row = self.rows[key]
        if op == "pause":
            assert row["state"] in ("review", "queued")
            row["previous"] = row["state"]
            row["state"] = "paused"
        else:
            assert op == "resume" and row["state"] == "paused"
            row["state"] = row["previous"]
        row["feedback"] = arg["feedback"]
        self.events.append(
            dict(arg, seq=len(self.events) + 1, actor=self.user, action=op)
        )


class Tests(unittest.TestCase):
    def setUp(self):
        self.jobs = plan()
        self.db = Queue(self.jobs)
        self.block = self.jobs[5]["id"]
        self.root = self.jobs[-1]["id"]
        self.fix = dict(block=self.block, version=2, reason="Проверить единицы")

    def request(self, action, user=FIRST, **kw):
        self.db.user = user
        p = dict(action=action)
        if action != "inbox":
            p.update(root=self.root, project=self.jobs[-1]["project"])
        p.update(kw)
        return manage(self.db, Queue.call, dict(USER=user, REV="2482e4e"), p)

    def test_departments(self):
        self.assertEqual(
            self.jobs,
            v["PLAN"](dict(v["BASE"], blocks=v["BLOCKS"]), profiles, "2482e4e"),
        )
        for n in range(1, 16):
            dept = str(n).zfill(2)
            jobs = plan(dept)
            self.assertEqual(len(jobs), 15)
            self.assertEqual(jobs[9]["code"], dept)
            self.assertEqual("office_method" in jobs[9]["data"], dept == "04")
            self.assertEqual(jobs[9]["depends"], [s["id"] for s in jobs[4:9]])
            self.assertTrue(all(s["depends"] == [jobs[0]["id"]] for s in jobs[4:9]))
        with self.assertRaises(ValueError):
            v["plan"](blocks=dict(v["BLOCKS"], leader="05"))

    def test_correct(self):
        result = self.request("correct", **self.fix)
        self.assertEqual(len(self.db.rows), 15)
        self.assertEqual(len(result["jobs"]), 7)
        self.assertEqual(len(result["retained"]), 8)
        updated = result["replaced"][self.block]
        lead = result["jobs"][1]
        self.assertEqual(lead["depends"][1], updated)
        self.assertEqual(lead["data"]["office_blocks"][1]["id"], updated)
        self.assertTrue(all(self.block not in s["depends"] for s in result["jobs"]))
        self.request("correct", apply=True, **self.fix)
        self.request("correct", apply=True, **self.fix)
        self.assertEqual(len(self.db.rows), 22)
        self.assertEqual(self.db.rows[self.root]["state"], "paused")
        for key in result["retained"]:
            self.assertEqual(self.db.rows[key]["state"], "accepted")
        for row in self.db.rows.values():
            if row["state"] == "queued":
                row["state"] = "accepted"
        self.request(
            "correct",
            root=result["root"],
            block=self.jobs[4]["id"],
            reason="Дата",
            version=3,
            apply=True,
        )

    def test_collision_rollback(self):
        plan2 = self.request("correct", **self.fix)
        self.db.rows[plan2["root"]] = self.db.rows[self.block]
        with self.assertRaisesRegex(ValueError, "id_conflict"):
            self.request("correct", apply=True, **self.fix)
        self.assertEqual(len(self.db.rows), 16)
        self.assertEqual(self.db.rows[self.root]["state"], "review")

    def test_invalid(self):
        for fields in [
            dict(project="foreign"),
            dict(block=str(uuid.uuid4())),
            dict(version=1),
            dict(user=SECOND),
            dict(apply=1),
        ]:
            with self.assertRaises(ValueError):
                self.request("correct", **(self.fix | fields))
        row = self.db.rows[self.jobs[4]["id"]]
        row["state"] = "blocked"
        with self.assertRaisesRegex(ValueError, "unresolved_input"):
            self.request("correct", **self.fix)
        row = self.db.rows[self.jobs[4]["id"]]
        row["project"] = "foreign"
        with self.assertRaisesRegex(ValueError, "wrong_project"):
            self.request("inspect")
        row = self.db.rows[self.jobs[4]["id"]]
        row["project"] = self.jobs[-1]["project"]
        row["depends"] = row["spec"]["depends"] = [self.root]
        with self.assertRaisesRegex(ValueError, "dependency_cycle"):
            self.request("inspect")

    def test_handoff(self):
        p = dict(to=SECOND, reason="Сверить итог", apply=True)
        event = self.request("handoff", **p)["event"]
        self.assertTrue(self.request("handoff", **p)["replay"])
        self.assertEqual(self.request("inbox")["items"], [])
        self.assertEqual(self.request("inbox", SECOND)["items"][0]["event"], event)
        for user, seq in ((FIRST, event), (SECOND, event + 1)):
            with self.assertRaises(ValueError):
                self.request("ack", user, event=seq, apply=True)
        self.request("ack", SECOND, event=event, apply=True)
        self.assertTrue(self.request("ack", SECOND, event=event, apply=True)["replay"])
        self.assertEqual(self.request("inbox", SECOND)["items"], [])
        self.assertEqual(self.db.rows[self.root]["state"], "review")
        self.assertEqual(len(self.db.rows), 15)

    def test_next_attempt(self):
        p = dict(to=SECOND, reason="Тот же вопрос", apply=True)
        first = self.request("handoff", **p)["event"]
        self.request("ack", SECOND, event=first, apply=True)
        self.db.rows[self.root].update(state="queued", attempt=1)
        second = self.request("handoff", **p)["event"]
        self.assertNotEqual(first, second)
        self.assertEqual(self.db.rows[self.root]["state"], "paused")
        self.assertEqual(self.request("inbox", SECOND)["items"][0]["event"], second)

    def test_manual_hold(self):
        for key in (self.root, self.block):
            self.db = Queue(self.jobs)
            self.db.rows[key].update(state="paused", feedback="manual hold")
            with self.assertRaisesRegex(ValueError, "resolve_pause_first"):
                self.request("correct", apply=True, **self.fix)
            self.assertEqual(len(self.db.rows), 15)

    def test_exact_replay(self):
        self.request("correct", apply=True, **self.fix)
        again = self.request("correct", apply=True, **self.fix)
        self.assertTrue(again["replay"])
        with self.assertRaisesRegex(ValueError, "id_conflict"):
            self.request(
                "correct", apply=True, **(self.fix | dict(reason="Иное основание"))
            )
        self.assertEqual(len(self.db.rows), 22)

    def test_research(self):
        for action in ("research", "boundary"):
            for founder in (FIRST, SECOND):
                self.db = Queue(self.jobs)
                self.request(action, block=self.block, reason="Нужен архив", apply=True)
                self.assertEqual(
                    self.request("inspect")["pending"][0]["action"], action
                )
                with self.assertRaisesRegex(ValueError, "resolve_pause_first"):
                    self.request("correct", apply=True, **self.fix)
                self.assertEqual(len(self.db.rows), 15)
                self.assertEqual(self.db.rows[self.root]["state"], "paused")
                self.db.user = founder
                self.db.call("resume", dict(id=self.root, feedback="Разрешено"))
                self.assertFalse(self.request("inspect")["pending"])
                self.assertFalse(self.request("inbox")["items"])


if __name__ == "__main__":
    unittest.main()
