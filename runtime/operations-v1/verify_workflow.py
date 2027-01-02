"""Offline regression of the CLI with an in-memory queue, never a server connection."""

import ast
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import io
import json
from pathlib import Path
import runpy
import threading
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parent


def read(name):
    return runpy.run_path(str(ROOT / name))


base = read("verify_management.py")
FIRST, SECOND = base["FIRST"], base["SECOND"]
V = base["v"]
COMP = read("composition.py")
DUTIES = json.loads((ROOT / "duties.json").read_bytes())
METHODS = read("methods.py")
CARDS = base["profiles"]
REV = "2482e4e"


def offline_staff():
    # Use the actual pure role builder without executing Unix login or dialog code.
    path = ROOT / "staff.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    tree.body = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "prepare"
    ]
    env = dict(
        REV=REV,
        methods=METHODS,
        cards=CARDS,
        titles={k: v["title"] for k, v in CARDS.items()},
        assembly=lambda: COMP,
    )
    exec(compile(tree, str(path), "exec"), env)
    return env


STAFF = offline_staff()


class Queue(base["Queue"]):
    def __init__(self, jobs):
        super().__init__(jobs)
        self.lock = threading.Lock()
        self.local = threading.local()
        self.barrier = None
        for row in self.rows.values():
            row["attempt"] = 1
            row["result"] = dict(
                marks=["ok"] * len(row["spec"]["checks"]), answer="Обследуется 1С УТ"
            )

    @contextmanager
    def transaction(self):
        self.local.locked = False
        try:
            yield
        except Exception:
            if self.local.locked:
                self.rows, self.events = self.local.snapshot
            raise
        finally:
            if self.local.locked:
                self.lock.release()

    def execute(self, sql):
        super().execute(sql)
        if self.barrier:
            self.barrier.wait(timeout=10)
        if not self.lock.acquire(timeout=10):
            raise TimeoutError("queue lock")
        self.local.locked = True
        self.local.snapshot = deepcopy((self.rows, self.events))

    def call(self, op, arg):
        if op != "review":
            return super().call(op, arg)
        row = self.rows[arg["id"]]
        if arg["attempt"] != row["attempt"]:
            raise ValueError("stale_review")
        if row["state"] != "review":
            raise ValueError("not_reviewable")
        if arg["accept"]:
            row["state"] = "accepted"
        else:
            row["returns"] += 1
            row["state"] = "blocked" if row["attempt"] >= 3 else "queued"
            if row["state"] == "queued":
                row["result"] = None
        row["feedback"] = arg["feedback"]
        self.events.append(
            dict(arg, seq=len(self.events) + 1, action=op, actor=self.user)
        )
        return dict(id=arg["id"], state=row["state"])


def invoke(db, args, payload=None, user=FIRST):
    fn = read("cli.py")["cli"]
    # Independent stdin streams even when two CLI calls enter at the same time.
    fn.__globals__["sys"] = SimpleNamespace(
        stdin=io.StringIO(json.dumps(payload, ensure_ascii=False))
    )
    if db is not None:
        db.user = user
    return fn(db, args, Queue.call, dict(STAFF, USER=user))


def plan(code="04-01"):
    return invoke(
        None,
        ["plan"],
        dict(V["BASE"], blocks=dict(V["BLOCKS"], leader=code[:2], code=code)),
    )


class Workflow(unittest.TestCase):
    def setUp(self):
        self.jobs = plan()
        self.root = self.jobs[-1]["id"]
        self.db = Queue(self.jobs)
        self.block = self.jobs[4]["id"]
        self.fix = dict(block=self.block, version=2, reason="Исправить дату среза")
        self.feedback = dict(feedback="Сверено")

    def manage(self, action, user=FIRST, **kw):
        payload = dict(
            root=self.root, project=V["BASE"]["project"], action=action, apply=True
        )
        return invoke(self.db, ["manage"], payload | kw, user)

    def test_project_and_dependency(self):
        with self.assertRaisesRegex(ValueError, "wrong_project"):
            self.manage("correct", project="elsewhere", **self.fix)
        self.db.rows[self.block]["state"] = "blocked"
        with self.assertRaisesRegex(ValueError, "invalid_predecessor"):
            invoke(
                self.db,
                ["review", self.root],
                dict(self.feedback, accept=True, attempt=1),
            )
        self.assertIn(self.block, self.manage("inspect")["open"][-1]["waiting_for"])
        self.assertFalse(self.db.events)

    def test_parallel_replay(self):
        self.db.barrier = threading.Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(self.manage, "correct", **self.fix) for _ in range(2)]
            results = [f.result(timeout=20) for f in calls]
        self.db.barrier = None
        self.assertEqual(results[0]["root"], results[1]["root"])
        self.assertEqual(sum(bool(x.get("replay")) for x in results), 1)
        self.assertEqual(len(self.db.rows), 22)
        self.assertEqual(len(self.db.events), 1)
        with self.assertRaisesRegex(ValueError, "superseded_job"):
            invoke(self.db, ["resume", self.root], self.feedback)
        with self.assertRaisesRegex(ValueError, "next_version_required"):
            self.manage("correct", **(self.fix | dict(version=3)))
        self.assertEqual(self.manage("inspect", root=results[0]["root"])["version"], 2)

    def test_handoff_return_and_stale_ack(self):
        args = dict(to=SECOND, reason="Передача")
        event = self.manage("handoff", **args)["event"]
        with self.assertRaisesRegex(ValueError, "recipient_ack_required"):
            invoke(self.db, ["resume", self.root], self.feedback)
        self.manage("ack", SECOND, event=event)
        with self.assertRaisesRegex(ValueError, "stale_review"):
            invoke(
                self.db,
                ["review", self.root],
                dict(self.feedback, attempt=0, accept=False),
                SECOND,
            )
        receipt = invoke(
            self.db,
            ["review", self.root],
            dict(self.feedback, attempt=1, accept=False),
            SECOND,
        )
        self.assertEqual(receipt["state"], "queued")
        row = self.db.rows[self.root]
        self.assertEqual(
            (row["owner"], row["returns"], row["result"]), (FIRST, 1, None)
        )
        row.update(attempt=2, state="review")
        current = self.manage("handoff", **args)["event"]
        self.assertTrue(self.manage("ack", SECOND, event=event)["replay"])
        self.assertEqual(row["state"], "paused")
        self.assertEqual(
            invoke(self.db, ["inbox"], user=SECOND)["items"][0]["event"], current
        )
        self.manage("ack", SECOND, event=current)
        self.assertEqual(row["state"], "review")

    def test_research(self):
        self.manage("research", block=self.block, reason="Архив")
        self.assertTrue(invoke(self.db, ["inbox"])["items"])
        invoke(self.db, ["resume", self.root], self.feedback, SECOND)
        self.assertFalse(invoke(self.db, ["inbox"])["items"])
        self.assertFalse(self.manage("inspect")["pending"])

    def test_old_evidence(self):
        row = self.db.rows[self.root]
        row["result"]["answer"] = "\n".join(
            f"{i}. Итог [F1:Обследуется 1С УТ]" for i in range(1, 4)
        )
        row["spec"]["data"]["facts"] = ["Система заменена"]
        with self.assertRaisesRegex(ValueError, "unresolved_evidence"):
            invoke(
                self.db,
                ["review", self.root],
                dict(self.feedback, attempt=1, accept=True),
            )
        self.assertFalse(self.db.events)

    def test_old_profile_manual_review(self):
        row = self.db.rows[self.root]
        row["result"]["answer"] = "\n".join(
            f"{i}. Итог [F1:Обследуется 1С УТ]" for i in range(1, 4)
        )
        stamp = row["spec"]["data"]["office_profile"]
        original = stamp["sha256"]
        stamp["sha256"] = "0" * 64
        decision = dict(self.feedback, attempt=1, accept=True)
        with self.assertRaisesRegex(ValueError, "assignment_profile_changed"):
            invoke(self.db, ["review", self.root], decision)
        self.assertFalse(self.db.events)
        self.db.rows[self.root]["spec"]["data"]["office_profile"]["sha256"] = original
        self.assertEqual(
            invoke(self.db, ["review", self.root], decision)["state"], "accepted"
        )

    def test_old_profile(self):
        self.db.rows[self.block]["spec"]["data"]["office_profile"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "assignment_profile_changed"):
            self.manage("correct", **self.fix)
        self.assertFalse(self.db.events)
        self.assertEqual(len(self.db.rows), 15)


class Duties(unittest.TestCase):
    def test_interface_designer_and_legacy_stamps(self):
        code = "05-08"
        card = STAFF["prepare"](code, method="extension")
        packet = card["packet"]
        self.assertEqual(card["manager"], "05")
        self.assertEqual(card["rights"], [])
        self.assertEqual(packet["knowledge"]["reference_ids"], list(range(5801, 5806)))
        self.assertEqual(packet["operation"]["steps"], packet["duty"]["operations"])
        self.assertEqual(len(packet["operation"]["steps"]), 5)
        self.assertEqual(card["office_method"]["version"], METHODS["CATALOG_SHA"])
        legacy = METHODS["select"]("05-07", "extension")
        self.assertEqual(legacy["version"], METHODS["VERSION"])
        with self.assertRaisesRegex(ValueError, "wrong_operation"):
            METHODS["verify"](code, {"office_method": dict(legacy, code=code)})

    def test_all_departments(self):
        self.assertEqual(set(CARDS), set(DUTIES))
        leaders = {code for code in DUTIES if "-" not in code}
        self.assertEqual(len(leaders), 15)
        checked = set()
        for code in sorted(set(DUTIES) - leaders):
            dept = code[:2]
            jobs = plan(code)
            self.assertEqual(len(jobs), 15)
            self.assertEqual(
                DUTIES[code]["reports_to"], DUTIES[dept]["title"] + " (" + dept + ")"
            )
            self.assertEqual(jobs[9]["depends"], [s["id"] for s in jobs[4:9]])
            for spec in jobs[4:10]:
                k = spec["code"]
                self.assertEqual(k, dept if "office_blocks" in spec["data"] else code)
                method = METHODS["verify"](k, spec["data"])
                entry = STAFF["prepare"](k, REV, method)
                self.assertEqual(entry["rights"], [])
                self.assertEqual(
                    entry["manager"],
                    dept
                    if "-" in k
                    else ("founders" if k in {"01", "14", "15"} else "01"),
                )
                self.assertEqual(entry["profile_stamp"], spec["data"]["office_profile"])
                self.assertEqual(entry["packet"]["duty"], DUTIES[k])
                self.assertEqual(DUTIES[k]["title"], CARDS[k]["title"])
                self.assertTrue(
                    all(
                        DUTIES[k].get(f)
                        for f in (
                            "authority",
                            "assignment",
                            "handover",
                            "return_and_escalation",
                            "restrictions",
                        )
                    )
                )
                checked.add(k)
        self.assertEqual(checked, set(DUTIES))
        print("Checked departments", len(leaders), "profiles", len(checked))


if __name__ == "__main__":
    unittest.main()
