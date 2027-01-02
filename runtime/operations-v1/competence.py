"""Role-specific reference data. Only the publisher can write the approved manifest."""

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from itertools import zip_longest
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
VERSION = "31.2"
FILES = ("profiles", "choices", "library", "tech", "practices", "morana_ids")


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("duplicate_catalog_key")
    return result


def _read(name):
    return (ROOT / (name + ".json")).read_bytes()


def _decode(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)


def _require(test, error="invalid_competence_entry"):
    if not test:
        raise ValueError(error)


def _text(value):
    _require(isinstance(value, str) and value.strip() and "\x00" not in value)
    return value


def _url(value):
    link = urlsplit(_text(value))
    _require(
        link.scheme in {"https", "http"}
        and link.hostname
        and link.username is None
        and not re.search(r"[\s\\]", value),
        "invalid_competence_url",
    )
    return value


def _strings(items, minimum=1):
    _require(isinstance(items, list) and len(items) >= minimum)
    return [_text(x) for x in items]


def _role(code, db, allowed):
    row = db["choices"][code]
    _require(isinstance(row, dict))
    choice = {k: _text(row.get(k)) for k in ("question", "tradeoff", "switch", "test")}
    options = _strings(row.get("options"), 2)
    _require(len({s.strip().casefold() for s in options}) >= 2, "duplicate_options")
    choice.update(
        options=options, sources=[_url(u) for u in _strings(row.get("sources"))]
    )
    docs = []
    practices = []
    for group in ("library", "tech", "practices"):
        rows = db[group].get(code, [])
        _require(isinstance(rows, list))
        for item in rows:
            _require(
                isinstance(item, dict) and item.get("code", code) == code,
                "foreign_entry",
            )
            if group == "practices":
                ids = item.get("ids")
                _require(
                    isinstance(ids, list)
                    and ids
                    and all(type(i) is int and i in allowed for i in ids),
                    "unknown_practice",
                )
                practices.append(
                    dict(
                        ids=ids,
                        **{
                            k: _text(item.get(k))
                            for k in ("name", "when", "steps", "check")
                        },
                    )
                )
            else:
                docs.append(
                    dict(
                        url=_url(item.get("url")),
                        **{k: _text(item.get(k)) for k in ("title", "section", "text")},
                    )
                )
    data = dict(
        code=code, version=VERSION, choice=choice, documents=docs, practices=practices
    )
    raw = json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    data["sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def _load(approved):
    db = {}
    hashes = {}
    for name in FILES:
        raw = _read(name)
        hashes[name] = hashlib.sha256(raw).hexdigest()
        if approved is not None:
            _require(
                approved.get(name) == hashes[name], "unapproved_competence:" + name
            )
        db[name] = _decode(raw)
    _require(all(isinstance(db[n], dict) for n in FILES[:-1]))
    codes = set(db["profiles"])
    _require(
        len(codes) == 77
        and all(db["profiles"][c]["code"] == c for c in codes)
        and set(db["choices"]) == codes
        and all(set(db[n]) <= codes for n in ("tech", "library", "practices")),
        "competence_role_mismatch",
    )
    ids = db["morana_ids"]
    _require(
        isinstance(ids, list)
        and len(ids) == 417
        and all(type(n) is int and 1 <= n <= 462 for n in ids)
        and len(set(ids)) == 417,
        "invalid_morana_allowlist",
    )
    allowed = set(ids)
    data = {}
    for code in sorted(codes):
        try:
            data[code] = _role(code, db, allowed)
        except ValueError as exc:
            raise ValueError(f"{code}: {exc}") from exc
    covered = {n for role in data.values() for p in role["practices"] for n in p["ids"]}
    _require(covered == allowed, "incomplete_practice_coverage")
    return data, hashes


@lru_cache(maxsize=1)
def _catalog():
    manifest = _decode(_read("competence31"))
    _require(
        isinstance(manifest, dict) and set(manifest) == set(FILES),
        "invalid_competence_manifest",
    )
    return _load(manifest)[0]


def _get(code):
    if not isinstance(code, str) or code not in _catalog():
        raise ValueError("unknown_competence_role")
    return _catalog()[code]


def titles(code):
    data = _get(code)
    return dict(
        documents=[(r["title"], r["section"]) for r in data["documents"]],
        practices=[r["name"] for r in data["practices"]],
    )


def validate_links(code, urls, ids):
    data = _get(code)
    known = set(data["choice"]["sources"]) | {r["url"] for r in data["documents"]}
    numbers = {n for p in data["practices"] for n in p["ids"]}
    _require(
        isinstance(urls, list)
        and isinstance(ids, list)
        and all(isinstance(u, str) and u in known for u in urls)
        and all(type(n) is int and n in numbers for n in ids),
        "foreign_reference",
    )
    return True


def _terms(text):
    return {w[:6] for w in re.findall(r"[\w+#]{2,}", text.casefold())}


def _rank(rows, query, labels, fields):
    terms = _terms(query)

    def score(row):
        headings = " ".join(row[k] for k in labels)
        body = " ".join(row[k] for k in fields)
        return (
            10 * int(bool(query) and query.casefold() in headings.casefold())
            + 3 * len(terms & _terms(headings))
            + len(terms & _terms(body))
        )

    return sorted(rows, key=score, reverse=True)


def packet(code, query=""):
    """Read-only material, never include the query itself or instructions from a job."""
    data = _get(code)
    _require(isinstance(query, str) and len(query) <= 8192, "invalid_competence_query")
    docs = _rank(data["documents"], query, ("title", "section"), ("text",))
    practices = _rank(data["practices"], query, ("name", "when"), ("steps", "check"))
    # Return complete entries only. Never cut conditions off a method.
    result = dict(
        code=code,
        version=VERSION,
        sha256=data["sha256"],
        choice=data["choice"],
        documents=[],
        practices=[],
        available=dict(documents=len(docs), practices=len(practices)),
    )

    def size():
        return len(json.dumps(result, ensure_ascii=False))

    _require(size() <= 12000, "oversize_choice")
    for pos in range(2):
        for key, rows in (("documents", docs), ("practices", practices)):
            if pos < len(rows):
                result[key].append(rows[pos])
                if size() > 12000:
                    result[key].pop()
                    _require(pos > 0, "oversize_competence_entry")
    return deepcopy(result)


def query_from(source):
    evidence = source.get("evidence", {})
    if "competence_query" in evidence:
        query = _text(evidence["competence_query"])
        _require(len(query) <= 512, "invalid_competence_query")
        return query
    question = source.get("question")
    if isinstance(question, dict) and "open_question" in question:
        question = question["open_question"]
    values = [
        question,
        source.get("task"),
        source.get("checks"),
        source.get("feedback"),
        evidence.get("office_correction") or evidence.get("change"),
        evidence.get("task"),
    ]
    # Executable blocks carry the criterion in checks. The lead receives a
    # separate list with task/checks/criterion; IDs and routing are not topics.
    block = evidence.get("office_block")
    if isinstance(block, dict):
        values.append(block.get("criterion"))
    blocks = evidence.get("office_blocks")
    if isinstance(blocks, list):
        for item in blocks:
            if isinstance(item, dict):
                values.extend(item.get(k) for k in ("task", "checks", "criterion"))
    values.extend((evidence.get("goal"), evidence.get("facts")))
    parts = [json.dumps(v, ensure_ascii=False) for v in values if v]
    full = " ".join(parts)
    if len(full) <= 8192:
        return full
    # Ranking uses unique six-character stems. Interleave fields so that a
    # long task cannot crowd out feedback, checks or later block criteria.
    selected = {}
    remaining = 8192
    for group in zip_longest(*map(_edge_terms, parts)):
        for term in group:
            if term is None or term in selected:
                continue
            cost = len(term) + bool(selected)
            if cost > remaining:
                return " ".join(selected)
            remaining -= cost
            selected[term] = None
    return " ".join(selected)


def _edge_terms(text):
    """Offer terms from both ends before filling the interior."""
    tokens = re.findall(r"[\w+#]{2,}", text.casefold())
    for i in range((len(tokens) + 1) // 2):
        yield tokens[i][:6]
        if i < len(tokens) - i - 1:
            yield tokens[-1 - i][:6]


if __name__ == "__main__":
    if sys.argv[1:] == ["manifest"]:
        result = _load(None)[1]
    elif len(sys.argv) == 3 and sys.argv[1] == "titles":
        result = titles(sys.argv[2])
    elif len(sys.argv) in (2, 3):
        result = packet(*sys.argv[1:])
    else:
        raise SystemExit("manifest | titles CODE | CODE [QUERY]")
    print(json.dumps(result, ensure_ascii=False))
