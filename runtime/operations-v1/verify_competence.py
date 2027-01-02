"""Offline tests, no filesystem writes. Use --live to check the assembled catalogue."""

import hashlib
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent


def read(name):
    return runpy.run_path(str(ROOT / name))


def encode(data):
    return json.dumps(data, ensure_ascii=False).encode()


def fake():
    codes = [f"{i:02}" for i in range(1, 78)]
    choice = dict(
        question="storage",
        options=["local", "remote"],
        switch="writers",
        tradeoff="latency",
        test="benchmark",
        sources=["https://example.org/ref"],
    )
    docs = [
        dict(
            title=name, section="Notes", url="https://example.org/" + name, text="cost"
        )
        for name in ("local", "remote", "graphs")
    ]
    practices = [
        dict(name="plan", when="planning", steps="read", check="date", ids=[i])
        for i in range(1, 418)
    ]
    return dict(
        profiles={c: dict(code=c) for c in codes},
        choices={c: choice.copy() for c in codes},
        library={"01": docs},
        tech={},
        practices={"01": practices},
        morana_ids=list(range(1, 418)),
    )


class Checks(unittest.TestCase):
    def setUp(self):
        self.data = fake()
        api = read("competence.py")
        self.api = api
        self.state = api["packet"].__globals__
        self.state["_read"] = lambda n: encode(self.data[n])
        self.data["competence31"] = api["_load"](None)[1]
        modules = {
            "competence.py": api,
            "knowledge.py": dict(
                packet=lambda c, m: dict(
                    code=c, method=m, version="30.1", reference_ids=[]
                )
            ),
            "references.py": dict(catalog=lambda: []),
            "duties.py": dict(duty=lambda c: dict(code=c)),
        }
        run = runpy.run_path
        with patch.object(
            runpy, "run_path", side_effect=lambda p: modules[Path(p).name]
        ):
            self.comp = run(str(ROOT / "composition.py"))

    def test_digest(self):
        first = self.api["packet"]("01")
        self.data["library"]["01"][-1]["text"] = "new"
        self.api["_catalog"].cache_clear()
        with self.assertRaisesRegex(ValueError, "unapproved_competence"):
            self.api["packet"]("01")
        self.data["competence31"] = self.api["_load"](None)[1]
        second = self.api["packet"]("01")
        self.assertEqual(first["documents"], second["documents"])
        self.assertNotEqual(first["sha256"], second["sha256"])

    def test_foreign(self):
        for code in (None, "01-01", "xyz", 1):
            with self.assertRaises(ValueError):
                self.api["packet"](code)
        check = self.api["validate_links"]
        self.assertTrue(check("01", ["https://example.org/graphs"], [1]))
        for role, links, ids in (
            ("02", ["https://example.org/graphs"], []),
            ("02", [], [1]),
            ("01", [], [True]),
            ("01", [], [418]),
        ):
            with self.assertRaises(ValueError):
                check(role, links, ids)

    def test_invalid_records(self):
        for change in (
            lambda d: d["practices"]["01"][0].update(ids=[418]),
            lambda d: d["practices"]["01"].pop(),
            lambda d: d["library"]["01"][0].update(url="file:///private"),
            lambda d: d["library"]["01"][0].update(code="03"),
            lambda d: d["choices"].pop("02"),
            lambda d: d["choices"]["11"].update(options=["one", "One"]),
        ):
            self.data = fake()
            change(self.data)
            with self.assertRaises(ValueError):
                self.api["_load"](None)
        with self.assertRaises(ValueError):
            self.api["_decode"](b'{"01":{},"01":{}}')

    def test_selection(self):
        api = self.api
        self.assertEqual(len(api["titles"]("01")["practices"]), 417)
        self.assertEqual(api["packet"]("02")["documents"], [])
        source = dict(question=dict(case="remote", open_question="graphs"))
        self.assertEqual(api["query_from"](source), '"graphs"')
        source["evidence"] = {"competence_query": "local"}
        self.assertEqual(api["query_from"](source), "local")
        self.assertEqual(
            api["packet"]("01", "graphs")["documents"][0]["title"], "graphs"
        )
        p = api["packet"]("01")
        p["choice"]["options"].clear()
        self.assertEqual(len(api["packet"]("01")["choice"]["options"]), 2)
        with self.assertRaises(ValueError):
            api["packet"]("01", "x" * 8193)

    def test_block_selection(self):
        api = self.api
        evidence = {"goal": "x" * 8300, "facts": ["y" * 8300]}
        source = dict(task="read", evidence=evidence)

        def first():
            return api["packet"]("01", api["query_from"](source))["documents"][0][
                "title"
            ]

        self.assertEqual(first(), "local")
        for key in ("checks", "feedback"):
            source[key] = ["graphs"] if key == "checks" else "graphs"
            self.assertEqual(first(), "graphs")
            del source[key]
        for key in ("office_correction", "change"):
            evidence[key] = "graphs"
            self.assertEqual(first(), "graphs")
            del evidence[key]
        evidence["office_block"] = {"index": 1, "leader": "04", "criterion": "graphs"}
        self.assertEqual(first(), "graphs")
        del evidence["office_block"]
        row = dict(id="not_a_topic", task="read", checks=["check"], criterion="graphs")
        evidence["office_blocks"] = [dict(task="test"), row]
        self.assertNotIn(row["id"], api["query_from"](source))
        self.assertEqual(first(), "graphs")
        row["criterion"] = "remote"
        self.assertEqual(first(), "remote")
        row.update(criterion="check", checks=["graphs"])
        self.assertEqual(first(), "graphs")
        row.update(task="remote", checks=["check"])
        self.assertEqual(first(), "remote")

    def test_instructions(self):
        c = self.comp
        entry = c["assemble"]("01")
        stamp = c["stamp"](entry)
        source = dict(
            evidence=dict(office_profile=stamp, facts=["graphs", "nottrusted"])
        )

        def render(code):
            head = json.dumps(dict(code=code, competence="injected"))
            return c["instructions"](code, source, head + "\nrule")

        out = render("01")
        self.assertNotIn("nottrusted", out)
        self.assertNotIn("injected", out)
        self.assertEqual(
            json.loads(out.splitlines()[0])["competence"]["documents"][0]["title"],
            "graphs",
        )
        with self.assertRaises(ValueError):
            render("02")
        source["answer"] = "proposed"
        self.assertEqual(
            json.loads(render("14").splitlines()[0])["competence"]["code"], "14"
        )
        with self.assertRaises(ValueError):
            render("08")
        entry.pop("competence")
        stamp["sha256"] = hashlib.sha256(
            json.dumps(
                entry, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        with self.assertRaises(ValueError):
            render("14")
        del source["answer"]
        with self.assertRaises(ValueError):
            render("01")


def live():
    api = read("competence.py")
    sizes = []
    for code, role in api["_catalog"]().items():
        queries = (
            [""]
            + [r["title"] for r in role["documents"]]
            + [r["name"] for r in role["practices"]]
        )
        for q in queries:
            p = api["packet"](code, q)
            if p["code"] != code:
                raise ValueError("foreign_role")
            api["validate_links"](
                code,
                p["choice"]["sources"] + [d["url"] for d in p["documents"]],
                [n for x in p["practices"] for n in x["ids"]],
            )
            sizes.append(len(json.dumps(p, ensure_ascii=False)))
    print(
        "roles", len(api["_catalog"]()), "queries", len(sizes), "max_chars", max(sizes)
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:
        live()
    else:
        unittest.main()
