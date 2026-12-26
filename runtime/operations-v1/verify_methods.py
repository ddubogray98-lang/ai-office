import runpy
import json

s = runpy.run_path("staff.py")
m = s["methods"]
p = runpy.run_path("director.py")["plan"]


def plan(**kw):
    return p(
        dict(
            project="test",
            kind="client",
            goal="Анализ закупок",
            facts=[],
            methods=True,
            due="2027-01-30T12:00:00+03:00",
        )
        | kw,
        s["titles"],
        s["REV"],
    )


def rejected(f, *args):
    try:
        f(*args)
    except ValueError:
        return
    raise AssertionError


n = 0
for k in s["titles"]:
    for name in m["library"][k]:
        card = s["prepare"](k, method=name)
        tag = card["office_method"]
        e = {"office_method": tag}
        original = json.dumps(s["prepare"](k)["packet"]) + "\nrule"
        for role, src in [
            (k, dict(evidence=e)),
            ("08" if k == "14" else "14", dict(evidence=e, answer="x")),
        ]:
            assert card["packet"]["operation"]["method"] in m["instructions"](
                role, src, original
            )
        assert m["instructions"](k, {}, original) == original
        rejected(m["verify"], k, {"office_method": dict(tag, version="old")})
        rejected(m["verify"], k, {"office_method": dict(tag, code="00")})
        n += 1
for fact, role in [
    ("1С УТ", "04-04"),
    ("1С:ERP", "04-05"),
    ("1C:КА", "04-05"),
    ("1С БП", "04-06"),
    ("1С ЗУП", "04-06"),
    ("1С", "04-03"),
    ("нет 1С УТ", "04-03"),
    ("1С УТ и 1С ERP", "04-03"),
    ("CRM", "04-03"),
    ("1С:ERP и ЗУП", "04-03"),
]:
    jobs = plan(facts=[fact])
    assert jobs[2]["code"] == role, (fact, jobs[2])
    assert len(jobs) == 9 and len(jobs[-1]["depends"]) == 8
    for j in jobs:
        assert m["verify"](j["code"], j["data"])
assert len(plan(methods=False)) == 8
assert len(plan(kind="internal", procurement=False)) == 6
j = plan(rates=["не согласовано"])
assert not j[-2]["data"]["rates_confirmed"] and not j[-3]["data"]["rates"]
assert not plan(rates=["test"], rates_decision=dict(approved=True, reference="test"))[
    -2
]["data"]["rates_confirmed"]
print("OK", s["USER"], len(s["titles"]), n)
