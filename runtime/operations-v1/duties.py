"""Должностные инструкции Office. Справочник не выдаёт прав."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

VERSION = "15b23302710d6b7a374189b156624446dd60ed7a4c42a9ac2a465969632f0dc8"
_raw = Path(__file__).with_name("duties.json").read_bytes().replace(b"\r\n", b"\n")
if hashlib.sha256(_raw).hexdigest() != VERSION:
    raise ValueError("duties_changed")
_catalog = json.loads(_raw)


def duty(code):
    if not isinstance(code, str) or code not in _catalog:
        raise ValueError("unknown_duty")
    return deepcopy(_catalog[code])
