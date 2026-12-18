"""The review playbook: the human-written half of each check.

A playbook is a CSV file, one row per kind of finding, written by a person who knows the
subject (a lawyer, from practice, research or a textbook), not by a model and not in code. It
opens in Excel or LibreOffice Calc. Columns:

    type        the finding type the tool emits (must match the tool's own name for it)
    label       a short name a reviewer recognises
    priority    auto | red | amber
                auto  : the tool's adapter decides from the amount and severity
                red   : always "check first" while open (e.g. a key filing detail or deadline)
                amber : never above amber
    why         why this kind of item matters, in a sentence; shown on every card of this type
    verify 1, verify 2, ...   what to check, most decisive first. Add as many columns as needed;
                empty cells are skipped.

Rows whose type starts with "#" are comments.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

PRIORITIES = ("auto", "red", "amber")


@dataclass
class Entry:
    type: str
    label: str = ""
    priority: str = "auto"
    why: str = ""
    verify: list[str] = field(default_factory=list)


def load(path: Path) -> dict[str, Entry]:
    out: dict[str, Entry] = {}
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:   # -sig: spreadsheet exports add a BOM
        reader = csv.DictReader(fh)
        steps = [c for c in reader.fieldnames or [] if c.strip().lower().startswith("verify")]
        for n, row in enumerate(reader, start=2):
            t = (row.get("type") or "").strip()
            if not t or t.startswith("#"):
                continue
            prio = (row.get("priority") or "auto").strip().lower() or "auto"
            if prio not in PRIORITIES:
                raise ValueError(f"{path}, row {n}: priority {prio!r} is not one of {PRIORITIES}")
            if t in out:
                raise ValueError(f"{path}, row {n}: type {t!r} appears twice")
            out[t] = Entry(t, (row.get("label") or "").strip(), prio, (row.get("why") or "").strip(),
                           [row[c].strip() for c in steps if (row.get(c) or "").strip()])
    return out
