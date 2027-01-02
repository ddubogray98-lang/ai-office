"""Должностные инструкции Office. Справочник не выдаёт прав."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

VERSION = "2829a622a80a84b83bf5b6b9a44453d2a2a7bf91d8567d4cd67acb612538fe63"
_raw = Path(__file__).with_name("duties.json").read_bytes().replace(b"\r\n", b"\n")
if hashlib.sha256(_raw).hexdigest() != VERSION:
    raise ValueError("duties_changed")
_catalog = json.loads(_raw)


def duty(code):
    if not isinstance(code, str) or code not in _catalog:
        raise ValueError("unknown_duty")
    return deepcopy(_catalog[code])
