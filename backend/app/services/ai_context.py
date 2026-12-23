"""Choose which tables go into the prompt and render them compactly.

Schema text (names, comments) comes from the customer's database and is UNTRUSTED: it is sanitized and the prompt
tells the model to treat it as data.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable

_STOP = {"the", "a", "an", "of", "for", "and", "or", "to", "in", "on", "by", "with", "me", "my", "show", "list", "get",
         "give", "all", "each", "per", "what", "which", "who", "how", "many", "much", "is", "are", "was", "were", "from",
         "that", "this", "than", "their", "them", "it", "do", "does", "find", "top", "number", "count", "total"}
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WORD = re.compile(r"[a-z0-9]+")
MAX_COMMENT = 200


def tokens(text: str) -> set[str]:
    out: set[str] = set()
    for w in _WORD.findall(_CAMEL.sub(" ", text or "").lower()):
        if w in _STOP or len(w) < 2:
            continue
        out.add(w)
        out.add(_singular(w))
    return out


def _singular(w: str) -> str:
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("ses", "xes", "zes", "ches", "shes")) and len(w) > 4:
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def clean(text: str | None, limit: int = MAX_COMMENT) -> str:
    """Untrusted text -> single line, no markup that could break out of the prompt's tags."""
    t = re.sub(r"\s+", " ", (text or "")).replace("<", " ").replace(">", " ").strip()
    return t[:limit]


@dataclass
class TableRef:
    schema: str
    table: dict[str, Any]

    @property
    def key(self) -> tuple[str, str]:
        return self.schema, self.table["name"]


@dataclass
class ContextResult:
    text: str
    included: list[str]
    total: int
    narrowed: bool


def all_tables(snapshot: dict, visible: Callable[[str, str], bool] | None = None) -> list[TableRef]:
    """Every table the caller may see. `visible` is the hook for per-table allow-lists (enforced from Stage 7)."""
    return [TableRef(s["name"], t) for s in snapshot["schemas"] for t in s["tables"]
            if visible is None or visible(s["name"], t["name"])]


def _score(ref: TableRef, q: set[str]) -> float:
    t = ref.table
    score = 3.0 * len(tokens(t["name"]) & q) + 0.5 * len(tokens(ref.schema) & q) + 1.0 * len(tokens(t.get("comment", "")) & q)
    for c in t["columns"]:
        score += 2.0 * len(tokens(c["name"]) & q) + 0.5 * len(tokens(c.get("comment", "")) & q)
    return score


def select_tables(refs: list[TableRef], question: str, max_tables: int) -> tuple[list[TableRef], bool]:
    """Everything if it fits; otherwise the best keyword matches plus their foreign-key neighbours."""
    if len(refs) <= max_tables:
        return refs, False
    q = tokens(question)
    by_key = {r.key: r for r in refs}
    ranked = sorted(refs, key=lambda r: (-_score(r, q), r.schema, r.table["name"]))
    seeds = [r for r in ranked if _score(r, q) > 0][: max(1, max_tables // 2)]
    chosen: dict[tuple[str, str], TableRef] = {r.key: r for r in seeds}
    neighbours: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for r in refs:
        for fk in r.table["foreign_keys"]:
            ref = (fk["ref_schema"], fk["ref_table"])
            if ref in by_key:
                neighbours[r.key].add(ref)
                neighbours[ref].add(r.key)
    for r in seeds:  # joins need the tables on the other end of the keys
        for n in sorted(neighbours[r.key]):
            if len(chosen) < max_tables:
                chosen.setdefault(n, by_key[n])
    for r in ranked:  # fill the remaining budget by relevance (or by connectivity when nothing matched at all)
        if len(chosen) >= max_tables:
            break
        chosen.setdefault(r.key, r)
    return sorted(chosen.values(), key=lambda r: r.key), True


def _qname(engine: str, database: str, schema: str, name: str) -> str:
    return name if engine == "mysql" and schema == database else f"{schema}.{name}"


def render(snapshot: dict, refs: list[TableRef]) -> str:
    engine, database = snapshot["engine"], snapshot.get("database", "")
    chosen = {r.key for r in refs}
    lines: list[str] = []
    for r in refs:
        t = r.table
        head = f"{'VIEW' if t['type'] == 'view' else 'TABLE'} {_qname(engine, database, r.schema, t['name'])}"
        if t.get("comment"):
            head += f"  -- {clean(t['comment'])}"
        lines.append(head)
        for c in t["columns"]:
            flags = ("PK " if c["is_primary_key"] else "") + ("" if c["nullable"] else "NOT NULL")
            tail = f"  -- {clean(c['comment'])}" if c.get("comment") else ""
            lines.append(f"  {clean(c['name'], 80)} {clean(c['type'], 60)} {flags}".rstrip() + tail)
        for fk in t["foreign_keys"]:
            if (fk["ref_schema"], fk["ref_table"]) in chosen:
                lines.append(f"  FK ({', '.join(fk['columns'])}) -> "
                             f"{_qname(engine, database, fk['ref_schema'], fk['ref_table'])}({', '.join(fk['ref_columns'])})")
        lines.append("")
    return "\n".join(lines).strip()


def build_context(snapshot: dict, question: str, max_tables: int,
                  visible: Callable[[str, str], bool] | None = None) -> ContextResult:
    refs = all_tables(snapshot, visible)
    picked, narrowed = select_tables(refs, question, max_tables)
    return ContextResult(render(snapshot, picked), [f"{r.schema}.{r.table['name']}" for r in picked], len(refs), narrowed)
