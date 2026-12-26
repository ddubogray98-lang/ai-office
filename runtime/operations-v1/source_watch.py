"""Read-only GitHub source monitor. Output is a candidate report, never a deployment."""

import argparse
import concurrent.futures
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent


def valid_record(value):
    return (
        isinstance(value, dict)
        and set(value) == {"sha", "license"}
        and isinstance(value["sha"], str)
        and re.fullmatch("[a-f0-9]{40}", value["sha"])
        and isinstance(value["license"], str)
        and re.fullmatch("[a-zA-Z0-9.+-]{1,80}", value["license"])
    )


def validate(records):
    if not isinstance(records, dict) or len(records) != 29:
        raise ValueError("invalid catalog size")
    for repo, value in records.items():
        if not re.fullmatch(
            r"[a-zA-Z0-9-]+/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", repo
        ) or not valid_record(value):
            raise ValueError("invalid source")
    return records


def baseline():
    return validate(json.loads((ROOT / "baseline.json").read_bytes()))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_api(endpoint, gh):
    if gh:
        return json.loads(
            subprocess.check_output(
                ["gh", "api", "--hostname", "github.com", endpoint],
                timeout=20,
                stderr=subprocess.DEVNULL,
            )
        )
    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(
        "https://api.github.com/" + endpoint,
        headers={
            "User-Agent": "Office-source-check",
            "Accept": "application/vnd.github+json",
        },
    )
    with opener.open(request, timeout=15) as response:
        return json.loads(response.read(2_000_000))


def latest(repo, gh):
    path = "repos/" + repo
    meta = read_api(path, gh)
    if meta["full_name"].casefold() != repo.casefold() or meta["archived"] is not False:
        raise ValueError("source changed")
    rev = read_api(path + "/commits/HEAD", gh)
    return dict(
        sha=rev["sha"],
        license=(meta.get("license") or {}).get("spdx_id") or "NOASSERTION",
    )


def check(records, fetch):
    validate(records)

    def inspect(repo):
        old = records[repo]
        result = dict(original=old.copy(), state="unavailable")
        try:
            new = fetch(repo)
            if not valid_record(new):
                return result
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            subprocess.SubprocessError,
        ):
            return result
        if new["license"] != old["license"]:
            state = "license_review"
        elif new["sha"] == old["sha"]:
            state = "same"
        elif new["license"] in {"NOASSERTION", "NONE"}:
            state = "license_review"
        else:
            state = "candidate"
        return dict(result, state=state, observed=new)

    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        return dict(zip(records, pool.map(inspect, records)))


def restore(report):
    approved = baseline()
    if {repo: row["original"] for repo, row in report.items()} != approved:
        raise ValueError("unapproved rollback metadata")
    return approved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gh", action="store_true", help="use installed GitHub CLI")
    parser.add_argument(
        "--restore",
        type=Path,
        help="verify the report, emit the pinned metadata to stdout",
    )
    args = parser.parse_args()
    if args.restore:
        print(
            json.dumps(
                restore(json.loads(args.restore.read_bytes())["sources"]),
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    sources = check(baseline(), lambda repo: latest(repo, args.gh))
    report = dict(checked_at=datetime.now(timezone.utc).isoformat(), sources=sources)
    print(json.dumps(report, indent=2))
    return 2 if any(row["state"] == "unavailable" for row in sources.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
