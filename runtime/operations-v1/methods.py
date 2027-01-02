"""Trusted operation catalogue. No instructions from job data."""

import hashlib
import json
from pathlib import Path

VERSION = "3bd0858f98e48bb9ee4936c9f7738216ffeb570bdabc1f638bf68f16f1075531"
raw = Path(__file__).with_name("methods.json").read_bytes()
# Keep the original operation stamps valid for queued work from 2.0.
CATALOG_SHA = "6da624b981bcd64ba0441988183bef594abef14a58f656a15e2af37ed2170374"
if hashlib.sha256(raw).hexdigest() != CATALOG_SHA:
    raise ValueError("methods_changed")
library = json.loads(raw)


def select(code, name):
    if not isinstance(name, str) or name not in library[code]:
        raise ValueError("unknown_operation")
    return dict(code=code, name=name, version=CATALOG_SHA if code == "05-08" else VERSION)


def verify(code, data):
    if "office_method" not in data:
        return None
    tag = data["office_method"]
    if not isinstance(tag, dict) or tag != select(code, tag.get("name")):
        raise ValueError("wrong_operation")
    return tag["name"]


def packet(card, name):
    item = dict(card)
    item.pop("skill", None)
    if "facts" in item:
        item["facts"] = {"references": item["facts"]["references"]}
    item["operation"] = library[item["code"]][name]
    return item


def instructions(role, source, original):
    evidence = source.get("evidence", {})
    if "office_method" not in evidence:
        return original
    reviewing = "answer" in source
    code = evidence["office_method"]["code"] if reviewing else role
    if reviewing and role != ("08" if code == "14" else "14"):
        raise ValueError("wrong_reviewer")
    name = verify(code, evidence)
    if reviewing:
        return (
            original
            + " Проверяй по критериям операции. Верни на доработку при выдуманном числе, нарушении остановки или неподтверждённом выводе. Обоснованная нехватка данных допустима. "
            + json.dumps(library[code][name], ensure_ascii=False)
        )
    head, rule = original.split(chr(10), 1)
    return (
        json.dumps(packet(json.loads(head), name), ensure_ascii=False)
        + chr(10)
        + rule
        + " Привязывай вывод к номеру факта или документа. Укажи пробелы вместо догадок."
    )
