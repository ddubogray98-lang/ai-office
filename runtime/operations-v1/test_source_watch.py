import unittest
from unittest.mock import Mock
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("source_watch", Path(__file__).with_name("source_watch.py"))
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.base = w.baseline()
        self.repo = next(k for k, row in self.base.items() if row["license"] == "MIT")
        self.fetch = Mock(side_effect=lambda repo: self.base[repo].copy())

    def test_same(self):
        report = w.check(self.base, self.fetch)
        self.assertEqual(len(report), 29)
        self.assertTrue(all(i["state"] == "same" for i in report.values()))

    def test_changed_then_rollback(self):
        changed = self.base[self.repo] | {"sha": "1" * 40}
        self.fetch.side_effect = lambda repo: (
            changed if repo == self.repo else self.base[repo]
        )
        report = w.check(self.base, self.fetch)
        self.assertEqual(report[self.repo]["state"], "candidate")
        self.assertEqual(w.restore(report), self.base)
        self.assertNotEqual(changed, self.base[self.repo])

    def test_failure_retains_all(self):
        self.fetch.side_effect = TimeoutError
        report = w.check(self.base, self.fetch)
        self.assertTrue(all(i["state"] == "unavailable" for i in report.values()))
        self.assertEqual(w.restore(report), self.base)

    def test_unknown_license(self):
        repo = next(
            k for k, row in self.base.items() if row["license"] == "NOASSERTION"
        )
        self.fetch.side_effect = lambda k: self.base[k] | {"sha": "1" * 40}
        self.assertEqual(
            w.check(self.base, self.fetch)[repo]["state"], "license_review"
        )

    def test_license_hold(self):
        self.fetch.side_effect = lambda repo: self.base[repo] | {"license": "Different"}
        report = w.check(self.base, self.fetch)
        self.assertEqual(report[self.repo]["state"], "license_review")
        self.assertEqual(w.restore(report), self.base)

    def test_invalid_repo(self):
        with self.assertRaises(ValueError):
            w.validate(self.base | {"../attacker": self.base[self.repo]})

    def test_tamper(self):
        report = w.check(self.base, self.fetch)
        report[self.repo]["original"]["sha"] = "no"
        with self.assertRaises(ValueError):
            w.restore(report)

    def test_wrong_response(self):
        self.fetch.side_effect = lambda repo: {"sha": "bad", "license": "MIT"}
        self.assertEqual(
            w.check(self.base, self.fetch)[self.repo]["state"], "unavailable"
        )


if __name__ == "__main__":
    unittest.main()
