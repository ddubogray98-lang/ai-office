"""Offline tests for Office analysis blocks. No account or work queue required."""

from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parent
PLAN = runpy.run_path(str(ROOT / "director.py"))["plan"]
METHODS = runpy.run_path(str(ROOT / "methods.py"))
PROFILES = METHODS["library"]
BASE = dict(
    project="sample-test",
    kind="client",
    goal="Анализ закупок",
    facts=["Обследуется 1С УТ"],
    due="2027-01-30T12:00:00+03:00",
    methods=True,
)
ITEMS = [
    dict(
        task=f"Проверь склад {n}",
        checks=["Дата среза", "Объём"],
        criterion="Исключены повторы",
    )
    for n in range(1, 6)
]
BLOCKS = dict(code="04-01", method="extension", items=ITEMS)


def plan(**fields):
    return PLAN(BASE | fields, PROFILES, "test-revision")


def rejected(**fields):
    try:
        plan(**fields)
    except ValueError:
        return
    raise AssertionError(fields)


def verify():
    original = plan()
    assert len(original) == 9
    assert all("office_proof" not in j["data"] for j in plan(methods=False))
    for n in range(1, 6):
        group = dict(BLOCKS, items=ITEMS[:n])
        jobs = plan(blocks=group)
        assert jobs == plan(blocks=group)
        assert len({j["id"] for j in jobs}) == len(original) + n + 1
        assert all(j["data"]["office_proof"] is True for j in jobs)
        assert jobs[0]["data"]["brief_sha256"] != original[0]["data"]["brief_sha256"]
        workers = [j for j in jobs if "office_block" in j["data"]]
        assert len(workers) == n
        for i, job in enumerate(workers):
            assert job["code"] == group["code"]
            assert METHODS["verify"](job["code"], job["data"]) == group["method"]
            assert job["depends"] == [jobs[0]["id"]]
            assert job["checks"][:-1] == ITEMS[i]["checks"]
            assert job["checks"][-1].endswith(ITEMS[i]["criterion"])
            assert job["data"]["office_block"] == dict(
                index=i + 1, total=n, leader="04"
            )
        (lead,) = [j for j in jobs if "office_blocks" in j["data"]]
        assert lead["code"] == "04" and len(lead["checks"]) == n
        assert METHODS["verify"]("04", lead["data"]) == "extension"
        assert lead["depends"] == [j["id"] for j in workers]
        assert lead["data"]["office_blocks"] == [
            dict(id=j["id"], **ITEMS[i]) for i, j in enumerate(workers)
        ]
        design = next(j for j in jobs if j["code"] == "05-01")
        assert lead["id"] in design["depends"]
        assert set(lead["depends"]) <= set(jobs[-1]["depends"])
    other = plan(blocks=BLOCKS, procurement=False, kind="internal")
    lead = next(j for j in other if "office_blocks" in j["data"])
    assert "office_method" not in lead["data"]
    rejected(blocks=BLOCKS, methods=False)
    for invalid in [
        None,
        {},
        dict(BLOCKS, code="04"),
        dict(BLOCKS, code="05-01"),
        dict(BLOCKS, method="unknown"),
        dict(BLOCKS, items=[]),
        dict(BLOCKS, items=ITEMS + [ITEMS[0]]),
        dict(BLOCKS, items=[ITEMS[0], dict(ITEMS[0], task=" Проверь СКЛАД   1 ")]),
    ]:
        rejected(blocks=invalid)
    for bad in [
        dict(checks=[]),
        dict(checks=["X", "x"]),
        dict(criterion=" "),
        dict(office_proof=False),
        dict(task="z" * 181),
    ]:
        rejected(blocks=dict(BLOCKS, items=[ITEMS[0] | bad]))
    print("OK blocks 1..5, parallel dependencies, lead, legacy, malformed requests")


if __name__ == "__main__":
    verify()
