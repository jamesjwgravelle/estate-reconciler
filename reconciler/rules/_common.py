"""Small helpers shared by the checks."""
from __future__ import annotations

import re
from decimal import Decimal

from ..extract import tokens
from ..models import Matter, Txn

# The executor's own pay, however the accounts word it ("Executor compensation", "Executor
# commission", "trustee's fees"). A real estate or brokerage commission is not this.
COMPENSATION = re.compile(r"\bcompensation\b|\b(executor|trustee|personal representative|estate trustee)'?s?\s+"
                          r"(commission|fees?)\b", re.I)


def is_compensation(description: str) -> bool:
    return bool(COMPENSATION.search(description))


def fmt(x: Decimal) -> str:
    return f"${x:,.2f}"


def days(a: Txn, b: Txn) -> int:
    return abs((a.date - b.date).days)


def similar(a: str, b: str) -> bool:
    return len(tokens(a) & tokens(b)) >= 1


def small_bank_items(m: Matter, materiality: Decimal) -> Decimal:
    """Net money out through bank items too small to flag (monthly fees and the like)."""
    return sum((b.amount if b.direction == "out" else -b.amount
                for b in m.bank if b.amount < materiality), Decimal(0))
