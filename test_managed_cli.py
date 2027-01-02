"""Queue CLI regression tests with synthetic jobs, no credentials or services."""

import io
import json
import runpy
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4


MODULE = Path(__file__).parent / "runtime" / "operations-v1" / "cli.py"
API = runpy.run_path(str(MODULE))


class ManagedCLI(unittest.TestCase):
    def setUp(self):
        self.key = str(uuid4())
        self.calls = []
        self.data = {"office_flow": {"step": "check"}}

    def transaction(self):
        return nullcontext()

    def execute(self, query):
        self.assertIn("pg_advisory_xact_lock", query)

    def call(self, db, cmd, payload):
        self.calls.append(cmd)
        if cmd == "get":
            return {"spec": {"data": self.data}}
        return cmd

    def invoke(self, args, payload):
        with patch("sys.stdin", io.StringIO(json.dumps(payload))):
            return API["cli"](self, args, self.call, {})

    def test_controlled_mutations_use_flow(self):
        for cmd, extra in [
            ("review", {"attempt": 1, "accept": True}),
            ("review", {"attempt": 1, "accept": False}),
            ("pause", {}),
            ("resume", {}),
        ]:
            with self.subTest(cmd=cmd, extra=extra):
                self.calls.clear()
                with self.assertRaisesRegex(ValueError, "managed_use_office_flow"):
                    self.invoke([cmd, self.key], {"feedback": "notes", **extra})
                self.assertEqual(self.calls, ["get"])

    def test_reserved_metadata(self):
        with self.assertRaisesRegex(ValueError, "managed_use_office_flow"):
            self.invoke(["submit"], {"data": {"office_flow": None}})
        self.assertFalse(self.calls)

    def test_management_cannot_modify_controlled_job(self):
        checked = API["_management_call"](self.call)
        with self.assertRaisesRegex(ValueError, "managed_use_office_flow"):
            checked(self, "pause", {"id": self.key})
        with self.assertRaisesRegex(ValueError, "managed_use_office_flow"):
            checked(self, "submit", {"data": self.data})
        self.assertEqual(self.calls, ["get"])

    def test_read_and_ordinary_review_still_work(self):
        self.assertEqual(self.invoke(["history", self.key], {}), "history")
        self.data = {}
        self.assertEqual(
            self.invoke(
                ["review", self.key], {"feedback": "ok", "attempt": 1, "accept": True}
            ),
            "review",
        )
        self.assertEqual(self.calls, ["history", "get", "review"])


if __name__ == "__main__":
    unittest.main()
