"""Offline acceptance checks. No external actions."""

import runpy
import json
from pathlib import Path
import asyncio
import uuid

root = Path(__file__).resolve().parent
c = runpy.run_path(str(root / "control.py"))
v = runpy.run_path(str(root / "verify_blocks.py"))
t = runpy.run_path(str(root / "model_transport.py"))
api = runpy.run_path(str(root / "cli.py"))["cli"]
key = str(uuid.uuid4())
src = dict(
    evidence=dict(office_proof=True, facts=["Цена 1 200 руб."]),
    checks=["Сумма"],
    answer="1. Всего 200 [F1:200 руб.]",
    prior=[],
)
t["PROFILES"]["14"] = "test"
data = dict(source=src)
for answer, expected in [
    (src["answer"], "redo"),
    ("1. НЕТ ДАННЫХ: дата операции", "clarify"),
]:
    src["answer"] = answer
    result = json.loads(asyncio.run(t["analyse"]("14", data, {})))
    assert result["marks"] == [expected]


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except ValueError:
        return
    raise AssertionError


src["evidence"]["office_proof"] = "true"
reject(asyncio.run, t["analyse"]("14", data, {}))
for scale, want in [("pilot", 125), ("working", 275), ("industrial", 550)]:
    result = c["index"](dict(scale=scale, pace="normal", support=True))
    assert result["software"] == want and result["support_six_months"] == round(
        want * 0.18, 2
    )
reject(c["index"], dict(scale="pilot", pace="urgent", support=1))
reject(v["plan"], blocks=v["BLOCKS"], rates=["X" * 895] * 6, facts=["a" * 898] * 12)
j = v["plan"](blocks=v["BLOCKS"])
design = next(x for x in j if x["code"] == "05-01")
assert all(i["id"] in design["depends"] for i in j if "office_block" in i["data"])
calls = []


def call(db, op, payload):
    calls.append(op)
    assert op == "get"
    return dict(
        result=dict(marks=["clarify"]),
        spec=dict(data=dict(office_proof=True), checks=["Пункт"]),
    )


api.__globals__["_input"] = lambda: dict(attempt=1, accept=True, feedback="review")
reject(api, None, ["review", key], call, {})
assert calls == ["get"]
for text, fragment in [
    ("Цена 1 200 руб.", "200 руб."),
    ("Цена 1.234.567 руб.", "567 руб."),
    ("Цена 1,234.56 руб.", "56 руб."),
]:

    def misgraded(db, op, payload):
        assert op == "get"
        return dict(
            result=dict(marks=["ok"], answer="1. Итог [F1:" + fragment + "]"),
            spec=dict(
                data=dict(office_proof=True, facts=[text]), checks=["Пункт"], depends=[]
            ),
        )

    reject(api, None, ["review", key], misgraded, {})
print(
    "OK transport rejection, missing data, approval gate, index, preflight, design dependencies"
)
