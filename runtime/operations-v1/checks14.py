"""Fixed checks on one private copy. Never import or execute a supplied module."""

import ast
import json
import os
import sqlite3
import statistics
import sys
from html.parser import HTMLParser
from pathlib import Path


def require(condition):
    if not condition:
        raise ValueError("invalid_fixture")


def numbers(values):
    require(type(values) is list and 1 <= len(values) <= 500)
    require(all(type(x) is int and abs(x) <= 10**8 for x in values))
    return values


def pairs(rows):
    require(type(rows) is list and 1 <= len(rows) <= 200)
    for row in rows:
        require(len(numbers(row)) == 2)
    return rows


class StaticPage(HTMLParser):
    """No active markup, external resources, CSS or navigation."""

    def handle_starttag(self, tag, attrs):
        require(
            tag
            in "html head title body main section div span p button label h1 h2 ul li header footer strong".split()
            and not attrs
        )

    def handle_endtag(self, tag):
        self.handle_starttag(tag, [])

    def handle_decl(self, decl):
        require(decl.lower() == "doctype html")


def validate(kind, data):
    if kind == "module":
        require(type(data) is str)
    elif kind == "page":
        require(type(data) is str and data.count("<") <= 300)
        parser = StaticPage()
        parser.feed(data)
        parser.close()
    elif kind == "series":
        numbers(data)
    elif kind == "training":
        require(
            type(data) is dict
            and set(data) == {"synthetic", "opening", "moves", "closing"}
        )
        require(data["synthetic"] is True)
        numbers([data["opening"], data["closing"]])
        numbers(data["moves"])
    elif kind in ("cases", "table"):
        pairs(data)
    elif kind == "health":
        require(type(data) is dict and set(data) == {"disk_percent", "running"})
        require(
            type(data["running"]) is bool
            and type(data["disk_percent"]) is int
            and 0 <= data["disk_percent"] <= 100
        )
    elif kind == "pipeline":
        require(
            type(data) is list
            and 1 <= len(data) <= 10
            and all(x in ("build", "test", "package") for x in data)
        )
    else:
        raise ValueError("unknown_fixture")


def browser(html):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        with pw.chromium.launch(
            chromium_sandbox=True,
            timeout=8000,
            args=[
                "--disable-background-networking",
                "--disable-component-update",
                "--host-resolver-rules=MAP * ~NOTFOUND",
            ],
        ) as chrome:
            ctx = chrome.new_context(
                java_script_enabled=False, offline=True, service_workers="block"
            )
            ctx.route("**/*", lambda route: route.abort())
            page = ctx.new_page()
            page.set_default_timeout(2500)
            page.set_content(
                """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'">"""
                + html
            )
            widths = []
            for width in (360, 1280):
                page.set_viewport_size({"width": width, "height": 760})
                if (
                    page.locator("h1").first.is_visible()
                    and page.locator("button").first.is_visible()
                    and page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth"
                    )
                ):
                    widths.append(width)
            return dict(ok=len(widths) == 2, widths=widths, chromium=chrome.version)


def check(action, data):
    if action in ("syntax", "functions"):
        try:
            compile(data, "sample", "exec")
            tree = ast.parse(data)
        except (ValueError, SyntaxError, RecursionError) as err:
            return dict(ok=False, line=getattr(err, "lineno", None))
        count = sum(
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            for n in ast.walk(tree)
        )
        return dict(
            ok=action == "syntax" or count > 0,
            functions=count,
            python=sys.version.split()[0],
        )
    if action == "layout":
        return browser(data)
    if action in ("unique_ids", "total_sql"):
        with sqlite3.connect("private.db") as db:
            db.execute("CREATE TABLE sample(id INTEGER, amount INTEGER)")
            db.executemany("INSERT INTO sample VALUES (?,?)", data)
            db.execute("PRAGMA query_only=ON")
            n, distinct, total = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT id), SUM(amount) FROM sample"
            ).fetchone()
            return dict(
                ok=action == "total_sql" or distinct == n,
                rows=n,
                distinct=distinct,
                total=total,
                sqlite=sqlite3.sqlite_version,
            )
    if action == "statistics":
        return dict(
            ok=True, count=len(data), total=sum(data), median=statistics.median(data)
        )
    if action == "balance_1c":
        expected = data["opening"] + sum(data["moves"])
        return dict(ok=expected == data["closing"], expected=expected, training=True)
    if action == "compare":
        failed = [i for i, (actual, expected) in enumerate(data) if actual != expected]
        return dict(ok=not failed, cases=len(data), failed=failed[:10])
    if action == "capacity":
        return dict(ok=data["running"] and data["disk_percent"] < 90, **data)
    if action == "stages":
        return dict(ok=data == ["build", "test", "package"], stages=len(data))
    raise PermissionError("unknown_check")


ACTIONS = {
    "syntax": "module",
    "functions": "module",
    "layout": "page",
    "unique_ids": "table",
    "total_sql": "table",
    "statistics": "series",
    "balance_1c": "training",
    "compare": "cases",
    "capacity": "health",
    "stages": "pipeline",
}

if __name__ == "__main__":
    if os.name == "posix":
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (6, 6))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if sys.argv[1] != "layout":
            resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2,) * 2)
    action = sys.argv[1]
    fixture = json.loads(Path("sample.json").read_bytes())
    validate(ACTIONS[action], fixture)
    print(json.dumps(check(action, fixture)))
