"""The sign-off sheet: the human half of the audit trail.

`sheet()` writes a CSV with one row per item that needs a person, red first. A reviewer fills
in their initials, a decision and a note, in a spreadsheet or by hand. `load()` reads it back,
and `status()` says what is still unreviewed. Rendering the report with the sheet produces a
record of who reviewed which flag, when, and what they decided.

Each row carries the report's fingerprint. A sheet filled in against one version of a report is
refused for any other version, so a decision can never attach to an item that has changed.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .model import DECISIONS, Report

COLUMNS = ["report", "id", "risk", "title", "reviewer", "decision", "date", "note"]


@dataclass
class SignOff:
    id: str
    reviewer: str
    decision: str
    date: str
    note: str


class FingerprintMismatch(ValueError):
    pass


def needs_review(r: Report) -> list:
    """Every item a person must decide on: all flags, and anything the tool cleared (a spot-check).
    Passes are listed in the report but not on the sheet."""
    return [i for i in r.triaged() if i.result in ("flag", "cleared")]


def sheet(r: Report, path: Path) -> Path:
    fp = r.fingerprint()
    with Path(path).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for i in needs_review(r):
            w.writerow([fp, i.id, i.risk, i.title, "", "", "", ""])
    return Path(path)


def load(r: Report, path: Path) -> dict[str, SignOff]:
    fp = r.fingerprint()
    out: dict[str, SignOff] = {}
    with Path(path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("report") != fp:
                raise FingerprintMismatch(
                    f"sign-off row for {row.get('id')} was made against report {row.get('report')}, "
                    f"not this one ({fp}). Generate a new sheet and carry the decisions over by hand.")
            decision = (row.get("decision") or "").strip().lower()
            if not decision:
                continue
            if decision not in DECISIONS:
                raise ValueError(f"item {row['id']}: decision {decision!r} is not one of {DECISIONS}")
            if not (row.get("reviewer") or "").strip():
                raise ValueError(f"item {row['id']}: a decision needs the reviewer's name or initials")
            out[row["id"]] = SignOff(row["id"], row["reviewer"].strip(), decision,
                                     (row.get("date") or "").strip(), (row.get("note") or "").strip())
    known = {i.id for i in r.items}
    unknown = set(out) - known
    if unknown:
        raise ValueError(f"sign-off sheet names items not in the report: {sorted(unknown)}")
    return out


def status(r: Report, signoffs: dict[str, SignOff] | None = None) -> dict:
    signoffs = signoffs or {}
    todo = needs_review(r)
    open_ = [i for i in todo if i.id not in signoffs]
    return {
        "fingerprint": r.fingerprint(),
        "to_review": len(todo),
        "reviewed": len(todo) - len(open_),
        "red_open": [i.id for i in open_ if i.risk == "red"],
        "amber_open": [i.id for i in open_ if i.risk == "amber"],
        "green_open": [i.id for i in open_ if i.risk == "green"],
        "complete": not open_,
    }
