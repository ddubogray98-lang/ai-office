import unittest
from unittest.mock import patch
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("competence", Path(__file__).with_name("competence.py"))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class QueryTests(unittest.TestCase):
    def test_long_fields(self):
        noise = " ".join(f"w{i:05}" for i in range(5000))
        for key in ["checks", "feedback", "criterion", "office_correction"]:
            for note in ("graphs " + noise, noise + " graphs"):
                evidence = {}
                item = dict(question=noise, task=noise, evidence=evidence)
                if key == "criterion":
                    evidence["office_block"] = dict(criterion=note)
                elif key == "office_correction":
                    evidence[key] = note
                else:
                    item[key] = note
                self.verify(item)

    def verify(self, item):
        query = c.query_from(item)
        self.assertLessEqual(len(query), 8192)
        docs = [
            dict(title=name, text="", section="")
            for name in ("local", "remote", "graphs")
        ]
        with patch.object(
            c,
            "_get",
            return_value=dict(documents=docs, practices=[], choice={}, sha256="test"),
        ):
            result = c.packet("01", query)
            self.assertEqual(result["documents"][0]["title"], "graphs")
        return query

    def test_permutation(self):
        blocks = [
            dict(
                id="hidden", task="x" * 9000, criterion="graphs" if i == 4 else "check"
            )
            for i in range(5)
        ]
        for i in range(5):
            ordered = blocks[i:] + blocks[:i]
            q = self.verify({"evidence": {"office_blocks": ordered}})
            self.assertNotIn("hidden", q)

    def test_override(self):
        self.assertEqual(
            c.query_from(
                dict(task="x" * 20000, evidence=dict(competence_query="given"))
            ),
            "given",
        )
        with self.assertRaises(ValueError):
            c.query_from(dict(evidence=dict(competence_query="x" * 513)))

    def test_short(self):
        self.assertEqual(
            c.query_from(dict(question="ask", checks=["ok"])), '"ask" ["ok"]'
        )


if __name__ == "__main__":
    unittest.main()
