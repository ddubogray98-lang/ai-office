"""Offline contract checks, no database or model needed."""

from pathlib import Path
import runpy
import unittest

proof = runpy.run_path(str(Path(__file__).with_name("proof.py")))
validate = proof["validate"]
instructions = proof["instructions"]
source = dict(
    checks=["Сверить", "Уточнить"],
    evidence=dict(office_proof=True, facts=["Заказано 20 шт., отменено 2 шт.", "УТ"]),
    prior=[dict(id="ab", answer="1. Получено 6 шт. [F1:приход 6 шт.]")],
)
a = "1. До прихода 18 [F1:Заказано 20 шт.] [F1:отменено 2 шт.]"
b = "2. Осталось 12 [P1:Получено 6 шт.]"


class Proof(unittest.TestCase):
    def test_correct(self):
        self.assertIn("P1", instructions(source))
        self.assertEqual(validate(source, a + "\n" + b), [])
        self.assertEqual(validate(source, a + "\n2. Система [F2:УТ]"), [])
        self.assertEqual(validate(dict(source, answer=b), a + "\n" + b), [])

    def test_wrong(self):
        for bad in (
            a,
            a + "\n" + b + "\nкомментарий",
            a + "\n" + a,
            b + "\n" + a,
            a + "\n" + b.replace("P1", "P2"),
            a + "\n" + b.replace("6 шт.", "7 шт."),
            a + "\n" + b.replace("P1", "F1"),
            a + "\n" + b.replace("P1", "P0"),
            a + "\n2. [F2:УТ]",
            a + "\n" + b + " ложная ссылка",
            a + "\n" + b + " [P3:ирония]",
            a + "\n2. НЕТ ДАННЫХ:",
            a + "\n2. НЕТ ДАННЫХ: дата [P8:выдуманная ссылка]",
            a + "\n2. Ссылка [F1:20]",
            a + "\n" + b.replace("6", "6\u200b"),
            a + "\n2. Нет подтверждения",
        ):
            with self.subTest(bad=bad):
                self.assertTrue(validate(source, bad)[0].startswith("redo:"))

    def test_missing(self):
        result = validate(source, a + "\n2. НЕТ ДАННЫХ: дата среза")
        self.assertTrue(result[0].startswith("clarify:2:"))
        self.assertTrue(validate(dict(source, checks=[]), "")[0].startswith("clarify:"))
        self.assertTrue(validate(dict(source, prior=[]), a + "\n" + b))

    def test_legacy(self):
        for data in ({}, {"evidence": {"office_proof": False}}):
            self.assertEqual(instructions(data), "")
            self.assertEqual(validate(data, "старый черновик"), [])

    def test_numeric(self):
        for original, partial in (
            ("Цена 1 200 руб.", "200 руб."),
            ("Цена 1 200 руб.", "Цена 1"),
            ("Цена 1\u00a0200 руб.", "200 руб."),
            ("Цена 1\u202f200 руб.", "Цена 1"),
            ("Цена 12,70 руб.", "Цена 12,"),
            ("Цена 12,70 руб.", ",70 руб."),
            ("Долг − 250 руб.", "250 руб."),
            ("Долг −\u00a0250 руб.", "250 руб."),
            ("Скидка 20%", "Скидка 20"),
            ("Скидка 20\u00a0%", "Скидка 20"),
            ("Заказано 120", "Заказано 12"),
            ("Заказано 12,7", "Заказано 12"),
            ("Заказано 120 штук", "20 штук"),
            ("Возврат −20 штук", "20 штук"),
        ):
            self.assertFalse(proof["_matches"](original, partial))
            self.assertTrue(proof["_matches"](original, original))

    def test_strict(self):
        answer = a + "\n" + b
        for value in (0, 1, "true", None):
            self.assertTrue(
                validate(
                    dict(source, evidence=dict(source["evidence"], office_proof=value)),
                    answer,
                )
            )
        self.assertTrue(
            validate(dict(source, prior=[dict(source["prior"][0], id="  ")]), answer)
        )
        self.assertTrue(validate(source, answer.ljust(901)))
        self.assertEqual(validate(source, answer.ljust(900)), [])
        blocked = dict(source, evidence=dict(source["evidence"], office_blocks=True))
        self.assertTrue(validate(blocked, answer))


if __name__ == "__main__":
    unittest.main()
