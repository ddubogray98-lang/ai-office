"""Offline acceptance checks. No network, server, or file changes."""

import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
kb = runpy.run_path(str(ROOT / "knowledge.py"))
packet = kb["packet"]
profiles = json.loads((ROOT / "profiles.json").read_bytes())
methods = json.loads((ROOT / "methods.json").read_bytes())


class Knowledge(unittest.TestCase):
    def test_all_assignments(self):
        self.assertEqual(len(profiles), 77)
        self.assertEqual(set(profiles), set(methods))
        self.assertEqual(set(profiles), set(kb["_ROLES"]))
        sources = set()
        for code, profile in profiles.items():
            expected = (
                profile["goal"] if "-" not in code else profile["facts"]["principle"]
            )
            for method in [None, *methods[code]]:
                with self.subTest(code=code, method=method):
                    result = packet(code, method)
                    self.assertEqual(result["principle"], expected)
                    self.assertTrue(result["guidance"].strip())
                    self.assertTrue(result["check"].strip())
                    self.assertEqual(result["principle_source"], packet(code)["source"])
                    if method is not None:
                        op = methods[code][method]
                        self.assertEqual(result["check"], op["output"])
                        self.assertIn(op["stop"], result["guidance"])
                    self.assertNotIn("https://", json.dumps(result))
                    sources.add(result["source"])
                    self.assertEqual(
                        kb["by_source"](
                            code,
                            method,
                            result["source"],
                            result["version"],
                            result["provenance"],
                        ),
                        result,
                    )
        self.assertEqual(len(sources), 166)

    def test_professional_cases(self):
        for code, method, principle, guidance in (
            ("04-04", "extension", "резерв", "расширениями"),
            ("04-04", "system", "резерв", "редакцию"),
            ("03-01", "extension", "ставка", "сопоставимого замера"),
            ("03-01", "estimate", "ставка", "границы часов"),
            ("07-01", "extension", "типы", "потерю ответа"),
        ):
            with self.subTest(code=code, method=method):
                item = packet(code, method)
                self.assertIn(principle, item["principle"])
                self.assertIn(guidance, item["guidance"])
        self.assertIn("основание нормы", packet("03-01", "extension")["check"])

    def test_invalid_assignments(self):
        for args in (
            ("XX",),
            ("04-04", "estimate"),
            ("03-01", ""),
            ("03-01", "base"),
            ("07-01", {}),
            ([], None),
        ):
            with self.assertRaises(ValueError):
                packet(*args)

    def test_wrong_citation(self):
        row = packet("03-01", "extension")
        for key, value in (
            ("source", "office/04-04/extension"),
            ("source", "office/03-01/estimate"),
            ("source", "https://example.invalid"),
            ("version", "29"),
            ("provenance", "office-registry"),
        ):
            bad = dict(row)
            bad[key] = value
            with self.assertRaises(ValueError):
                kb["by_source"](
                    "03-01",
                    "extension",
                    bad["source"],
                    bad["version"],
                    bad["provenance"],
                )

    def test_invalid_internal_record(self):
        for key in ("base", "extension"):
            row = kb["_ROLES"]["04-04"]["records"][key]
            for field, value in (
                ("status", "withdrawn"),
                ("version", "29"),
                ("code", "03-01"),
                ("provenance", "external"),
                ("source", "office/07-01/base"),
            ):
                with patch.dict(row, {field: value}), self.assertRaises(ValueError):
                    packet("04-04", "extension")

    def test_registry(self):
        self.assertEqual(len(kb["_REFERENCES"]), 117)
        for number in [*range(1, 113), *range(5801, 5806)]:
            roles = kb["roles_for_reference"](number)
            self.assertTrue(roles)
            for code in roles:
                ids = packet(code)["reference_ids"]
                if kb["_REFERENCES"][str(number)]["status"] == "pointer":
                    self.assertIn(number, ids)
                    self.assertEqual(kb["reference"](code, number)["status"], "pointer")
                else:
                    self.assertNotIn(number, ids)
                    with self.assertRaises(ValueError):
                        kb["reference"](code, number)
        for code, number in (
            ("04-04", 18),
            ("03-01", 9),
            ("07-01", 86),
            ("01", True),
            ("01", "1"),
        ):
            with self.assertRaises(ValueError):
                kb["reference"](code, number)
        self.assertIn("Python", kb["reference"]("07-01", 38)["title"])

    def test_changed_files(self):
        original = Path.read_bytes
        for target in ("knowledge.json", "profiles.json", "methods.json"):

            def changed(path):
                return original(path) + (b" " if path.name == target else b"")

            with (
                patch.object(Path, "read_bytes", changed),
                self.assertRaises(ValueError),
            ):
                kb["_load"]()

    def test_isolation(self):
        row = packet("04-04")
        row["reference_ids"].clear()
        self.assertIn(86, packet("04-04")["reference_ids"])


if __name__ == "__main__":
    unittest.main()
