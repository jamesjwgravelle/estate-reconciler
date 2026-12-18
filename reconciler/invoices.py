"""Read a lawyer's invoice (a text document) into time entries and stated totals.

Expected shape, one time entry per line, then the totals:

    2023-04-04 | JW | Review and file probate application | 1.50 | 450.00 | 675.00
    Fees: $13,000.00
    HST (13%): $1,690.00
    Total due: $14,690.00

or, as many billing systems print it:

    2024-08-22 | R. Sterling |  2.4 hrs @ $550.00 | $ 1,320.00 | Review draft agreement
    Total Professional Legal Fees:   $ 16,560.00
    HST at 13%:                      $  2,398.50
    TOTAL INVOICE PAYABLE (HST-Inclusive): $ 20,848.50

Amounts on time entries are before tax. A negative entry is a credit.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from .models import Evidence, Matter, TextDoc

ENTRY = re.compile(r"^(\d{4}-\d{2}-\d{2})\s*\|\s*(\w+)\s*\|\s*(.+?)\s*\|\s*(-?[\d.]+)\s*\|\s*([\d.,]+)\s*\|\s*(-?[\d,]+\.\d{2})\s*$")
# date | timekeeper | 2.4 hrs @ $550.00 | $ 1,320.00 | description, with "|" or a run of spaces
# between columns ("2024-10-28  J. Arsenault    2.8h @ $330.00  $  924.00  Draft releases").
_SEP = r"(?:\s*\|\s*|\s{2,})"
ENTRY_HOURS_AT = re.compile(rf"^(\d{{4}}-\d{{2}}-\d{{2}}){_SEP}([^|]+?){_SEP}(-?[\d.]+)\s*(?:h|hrs?|hours?)\s*@\s*\$?\s*"
                            rf"([\d,]+\.\d{{2}}){_SEP}\$?\s*(-?[\d,]+\.\d{{2}}){_SEP}(.+?)\s*$", re.I)
MONEY = re.compile(r"\$\s*([0-9][0-9,]*\.[0-9]{2})")
# Label on a totals line -> what it states. The first label found in a line wins, so totals come
# before "hst" ("TOTAL ACCOUNT PAYABLE (HST-INCLUSIVE)" is a total, not the tax line).
LABELS = {"total professional legal fees": "fees", "total professional fees": "fees", "total due": "total",
          "total invoice payable": "total", "total account payable": "total", "total amount due": "total",
          "subtotal": "subtotal", "fees:": "fees", "hst": "tax"}


@dataclass
class TimeEntry:
    date: date
    timekeeper: str
    description: str
    hours: Decimal
    rate: Decimal
    amount: Decimal
    evidence: Evidence


@dataclass
class Invoice:
    doc: TextDoc
    entries: list[TimeEntry] = field(default_factory=list)
    stated: dict[str, tuple[Decimal, Evidence]] = field(default_factory=dict)   # fees, tax, total

    def get(self, key: str) -> Optional[Decimal]:
        return self.stated[key][0] if key in self.stated else None


def _num(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def parse_invoice(doc: TextDoc) -> Invoice:
    inv = Invoice(doc)
    for i, line in enumerate(doc.lines, start=1):
        ev = Evidence(doc.name, f"line {i}", line.strip())
        hit = ENTRY.match(line.strip())
        if hit:
            d, who, desc, hours, rate, amount = hit.groups()
            inv.entries.append(TimeEntry(date.fromisoformat(d), who, desc, _num(hours), _num(rate), _num(amount), ev))
            continue
        hit = ENTRY_HOURS_AT.match(line.strip())
        if hit:
            d, who, hours, rate, amount, desc = hit.groups()
            inv.entries.append(TimeEntry(date.fromisoformat(d), who, desc, _num(hours), _num(rate), _num(amount), ev))
            continue
        money = MONEY.search(line)
        head = line[:money.start()].strip().lower() if money else ""
        for label, key in LABELS.items():
            if money and label in head and (key != "fees" or head.startswith(label)):
                inv.stated.setdefault(key, (_num(money.group(1)), ev))
                break
    return inv


def invoices(m: Matter) -> list[Invoice]:
    return [parse_invoice(d) for d in m.texts if d.doc_type == "legal_invoice"]
