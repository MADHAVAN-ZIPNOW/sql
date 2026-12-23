"""CSV export of a query result. Spreadsheet formula injection is neutralized (OWASP CSV injection)."""
from __future__ import annotations

import csv
import io
import json
import re
from typing import Any

_NUMBER = re.compile(r"^[+-]?\d+(\.\d+)?([eE][+-]?\d+)?$")
_DANGEROUS_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    if isinstance(v, str) and v.startswith(_DANGEROUS_START) and not _NUMBER.match(v):
        return "'" + v  # a leading quote stops Excel/Sheets from evaluating it as a formula
    return v


def to_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO(newline="")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([safe_cell(c) for c in columns])
    for r in rows:
        w.writerow([safe_cell(c) for c in r])
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel opens UTF-8 correctly
