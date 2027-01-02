"""Local Office guidance. Registry entries are pointers, never supporting text."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = "30.1"
SHA256 = "18eeac5a315ae334ac8a86d16036fffdae119e508bf7fdea68e24f7c34edc468"


def _read(name, expected):
    raw = (ROOT / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("knowledge_revision_mismatch:" + name)
    return raw


def _load():
    data = json.loads(_read("knowledge.json", SHA256))
    if data["version"] != VERSION:
        raise ValueError("stale_knowledge")
    # Bind this edition to the actual profile and operation files on disk.
    _read("profiles.json", data["profiles"])
    _read("methods.json", data["methods"])
    return data["roles"], data["references"]


_ROLES, _REFERENCES = _load()
_BY_SOURCE = {
    row["source"]: (code, key)
    for code, role in _ROLES.items()
    for key, row in role["records"].items()
}


def _role(code):
    if not isinstance(code, str) or code not in _ROLES:
        raise ValueError("unknown_knowledge_role")
    return _ROLES[code]


def _record(code, method):
    records = _role(code)["records"]
    if method is not None and (
        not isinstance(method, str) or method == "base" or method not in records
    ):
        raise ValueError("unknown_knowledge_method")
    key = "base" if method is None else method
    row = records[key]
    if row["status"] != "active" or row["version"] != VERSION:
        raise ValueError("stale_knowledge")
    origin = "office-profile" if method is None else "office-method"
    if (
        row["code"] != code
        or row["method"] != method
        or row["source"] != f"office/{code}/{key}"
        or row["provenance"] != origin
    ):
        raise ValueError("foreign_knowledge_source")
    return row


def _pointer(code, number):
    role = _role(code)
    if type(number) is not int or number not in role["reference_ids"]:
        raise ValueError("foreign_reference")
    item = _REFERENCES[str(number)]
    if code not in item["roles"] or item["provenance"] != "office-registry":
        raise ValueError("foreign_reference")
    return item


def reference(code, number):
    """Return only registry metadata. No file or URL is opened."""
    item = _pointer(code, number)
    if item["status"] != "pointer":
        raise ValueError("reference_needs_verification")
    return {k: v for k, v in item.items() if k != "roles"}


def packet(code, method=None):
    """Fail closed for unknown assignments, including an explicit empty method."""
    role = _role(code)
    base = _record(code, None)
    row = base if method is None else _record(code, method)
    pointers = [
        n for n in role["reference_ids"] if _pointer(code, n)["status"] == "pointer"
    ]
    return dict(
        code=code,
        method=method,
        principle=role["principle"],
        guidance=row["guidance"] + " " + role["caution"],
        check=row["check"],
        source=row["source"],
        principle_source=base["source"],
        version=VERSION,
        provenance=row["provenance"],
        reference_ids=pointers,
    )


def by_source(code, method, source, version, provenance):
    """Resolve a saved internal citation only for its original assignment."""
    if not isinstance(source, str) or source not in _BY_SOURCE:
        raise ValueError("unknown_knowledge_source")
    row = _record(code, method)
    if row["source"] != source or row["provenance"] != provenance:
        raise ValueError("foreign_knowledge_source")
    if version != row["version"]:
        raise ValueError("stale_knowledge")
    return packet(code, method)


def roles_for_reference(number):
    """Reverse catalogue lookup, including restricted pointers, without content."""
    if type(number) is not int or str(number) not in _REFERENCES:
        raise ValueError("unknown_reference")
    return tuple(_REFERENCES[str(number)]["roles"])
