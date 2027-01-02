"""Print a fresh synthetic draft to stdout. Never edits the registry."""

import copy
import datetime as dt
import json
from pathlib import Path
import runpy
import sys
import tempfile

DATA = {
    "module": "def sum_two(a,b):\n    return a+b\n",
    "series": [3, 4, 8],
    "table": [[1, 3], [2, 4]],
    "training": {"synthetic": True, "opening": 10, "moves": [5, -2], "closing": 13},
    "cases": [[2, 2], [5, 5]],
    "health": {"disk_percent": 72, "running": True},
    "pipeline": ["build", "test", "package"],
}


def draft():
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return {
        "roles": {
            "07-01": ["syntax", "functions"],
            "07-02": ["unique_ids", "total_sql"],
            "07-03": ["balance_1c"],
            "04-07": ["statistics"],
            "04-01": ["statistics"],
            "08-01": ["compare"],
            "09-01": ["capacity"],
            "09-04": ["stages"],
        },
        "required": {
            "07-01": ["syntax"],
            "07-02": ["unique_ids"],
            "07-03": ["balance_1c"],
            "04-07": ["statistics"],
            "04-01": ["statistics"],
            "08-01": ["compare"],
            "09-01": ["capacity"],
            "09-04": ["stages"],
        },
        "sources": {
            k: dict(
                origin="synthetic", revision="v1", captured=now, data=copy.deepcopy(v)
            )
            for k, v in DATA.items()
        },
    }


def verify():
    """Run all required checks without changing the installed registry."""
    api = runpy.run_path(str(Path(__file__).resolve().with_name("stations14.py")))
    record = api["validate"]("demo", draft(), True)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp).resolve() / "products14.json"
        path.write_bytes(api["pack"]({"demo": record}))
        results = {
            code: api["observe"]("demo", code, required[0], registry_path=path)
            for code, required in record["required"].items()
        }
    if not results or not all(item["ok"] for item in results.values()):
        raise ValueError("demo_failed")
    return results


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        print(json.dumps(verify()))
    elif not sys.argv[1:]:
        print(json.dumps({"demo": draft()}))
    else:
        raise SystemExit("usage: demo14.py [--verify]")
