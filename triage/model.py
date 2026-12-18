"""The common findings format: one record per check, from any tool.

A tool (the reconciler, permitkit, a RAG pipeline) turns its own results into a Report made
of Items. Everything downstream (the triage report, the sign-off sheet, a second-model
judge) reads only this format, so it never needs to know which tool produced the items.

The same format is written down as JSON Schema in schema.json, for tools that are not
written in Python.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Optional

FORMAT_VERSION = "1.0"

# Red: check this first. A wrong answer here is costly (a key filing detail, a large amount,
# something the tool could not settle). Amber: needs a person, but not first. Green: passed,
# or cleared by the tool with its reasons shown, for a spot-check.
RISKS = ("red", "amber", "green")
RISK_ORDER = {r: n for n, r in enumerate(RISKS)}

# What the check came back with.
#   flag    : something to look at
#   cleared : first flagged, then explained by the tool (show the explanation; spot-check it)
#   pass    : ran and found nothing
#   info    : a note, not a result
RESULTS = ("flag", "cleared", "pass", "info")

# Who or what reached the result. A reviewer weighs a code check differently from a model's
# reading, so the report always says which it was.
#   code  : deterministic code (matching, sums, dates)
#   model : a language model's reading
#   code+model : code raised it, a model investigated
#   rule  : routed to a person by a fixed rule, without asking a model
BASES = ("code", "model", "code+model", "rule")

DECISIONS = ("confirmed", "cleared", "escalated", "n/a")


@dataclass
class Evidence:
    doc: str                 # document name, relative to the matter or project
    locator: str             # page, line, row, section: wherever a person would look
    quote: str = ""          # the exact text relied on, if any


@dataclass
class SecondOpinion:
    """A second reviewer's view of an item (a different model, or a person). Optional."""
    reviewer: str            # e.g. "qwen3.6:35b" or a person's initials
    view: str                # "agree" | "disagree" | "unsure"
    reason: str = ""


@dataclass
class Item:
    id: str                  # stable within the report; shown to the reviewer ("R1", "A4", ...)
    check: str               # what was checked, in words ("Bank record matches the accounts")
    title: str               # one line: what was found
    result: str              # see RESULTS
    risk: str                # see RISKS
    risk_reason: str = ""    # why the item is at this level, in words ("$8,450 counted, above $5,000")
    why: str = ""            # why it was flagged (or why it passed / was cleared)
    verify: list[str] = field(default_factory=list)    # what a person should check, in order
    evidence: list[Evidence] = field(default_factory=list)
    basis: str = "code"      # see BASES
    basis_detail: str = ""   # e.g. "3 of 3 runs agreed; second reviewer confirmed"
    amount: Optional[str] = None       # dollars in question, as a decimal string, if any
    confidence: Optional[float] = None # 0..1, only where the tool has a real measure of it
    category: str = ""
    source_ref: str = ""     # how the tool itself names this item ("item 4", "S1-16")
    second_opinion: Optional[SecondOpinion] = None
    tags: list[str] = field(default_factory=list)   # "question": an open question for a person, not a finding


@dataclass
class Report:
    tool: str                # "estate-reconciler"
    tool_version: str
    subject: str             # the matter, filing or document set reviewed
    generated: str           # ISO date-time
    items: list[Item] = field(default_factory=list)
    scope: str = ""          # what was reviewed, in a sentence
    method: str = ""         # how the checks work and their limits, in a paragraph
    headline: str = ""       # the tool's own one-sentence bottom line ("$63,628.25 in question across 27 items")
    format_version: str = FORMAT_VERSION

    # -- serialisation ------------------------------------------------------------------------

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, d: dict) -> "Report":
        items = []
        for i in d.get("items", []):
            i = dict(i)
            i["evidence"] = [Evidence(**e) for e in i.get("evidence", [])]
            if i.get("second_opinion"):
                i["second_opinion"] = SecondOpinion(**i["second_opinion"])
            items.append(Item(**i))
        return cls(**{**d, "items": items})

    @classmethod
    def load(cls, path) -> "Report":
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

    # -- integrity ----------------------------------------------------------------------------

    def fingerprint(self) -> str:
        """A short hash of everything a reviewer signs off on. A sign-off sheet records it, so a
        sheet can never be silently applied to a report whose items have changed."""
        body = json.dumps({"tool": self.tool, "subject": self.subject,
                           "items": [asdict(i) for i in self.items]}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]

    # -- order --------------------------------------------------------------------------------

    def triaged(self) -> list[Item]:
        """Red first, then amber, then green. Within a level, flags before cleared items before
        passes, then larger amounts first; otherwise the tool's own order is kept."""
        result_order = {"flag": 0, "cleared": 1, "info": 2, "pass": 3}

        def key(pair):
            n, i = pair
            amt = -float(i.amount) if i.amount else 0.0
            return (RISK_ORDER[i.risk], result_order[i.result], amt, n)
        return [i for _, i in sorted(enumerate(self.items), key=key)]


def validate(r: Report) -> list[str]:
    """Problems that would make the report misleading. Empty list means it is sound."""
    errors = []
    ids = [i.id for i in r.items]
    if len(ids) != len(set(ids)):
        errors.append("item ids are not unique")
    for i in r.items:
        where = f"item {i.id}"
        if i.risk not in RISKS:
            errors.append(f"{where}: risk {i.risk!r} is not one of {RISKS}")
        if i.result not in RESULTS:
            errors.append(f"{where}: result {i.result!r} is not one of {RESULTS}")
        if i.basis not in BASES:
            errors.append(f"{where}: basis {i.basis!r} is not one of {BASES}")
        if i.result in ("flag", "cleared") and not i.evidence:
            errors.append(f"{where}: a {i.result} item must cite evidence")
        if i.result == "flag" and not i.verify:
            errors.append(f"{where}: a flagged item must say what to verify")
        if i.result == "flag" and i.risk == "green":
            errors.append(f"{where}: an open flag cannot be green")
        if i.confidence is not None and not 0 <= i.confidence <= 1:
            errors.append(f"{where}: confidence must be between 0 and 1")
        if i.amount is not None:
            try:
                float(i.amount)
            except ValueError:
                errors.append(f"{where}: amount {i.amount!r} is not a number")
    return errors
