"""Load a matter folder.

Conventions (see README, "What goes in the matter folder"):
  *.csv                  recognised by header: a bank record (date, debit/credit or a signed
                         amount, balance) or the executor's accounts (date, type/amount or
                         inflow/outflow). Synonyms for each column are in COLUMNS.
  *accounts_summary*.txt the totals the executor reports ("Total receipts: $...")
  anything else .txt/.md/.pdf, in any subfolder: narrative documents (letters, notices, the will)
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

from .extract import classify_doc
from .models import Evidence, Matter, TextDoc, Txn

MONEY = re.compile(r"\$\s*([0-9][0-9,]*(?:\.[0-9]{2})?)")
ISO_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
# Summary lines, wherever the label sits on the line ("Total receipts:", "Add: Total Receipts (...)").
SUMMARY_KEYS = {
    re.compile(r"\btotal (estate )?receipts\b"): "total_receipts",
    re.compile(r"\btotal disbursements\b"): "total_disbursements",
    re.compile(r"\bbalance on hand\b|\bclosing (cash )?balance\b"): "balance_on_hand",
}

# Column names seen in accounts and bank exports, mapped to the names used here. Matching is on
# the header, not the file name, so a file called executor_accounts.csv or statement.csv works.
# A header is compared lower-cased, with anything in brackets dropped ("Signed Amount (CAD)").
COLUMNS = {
    "date": ("date", "posted date", "posting date", "transaction date", "txn date", "entry date", "entrydate"),
    "id": ("entry_id", "entry id", "itemno", "item no", "item", "id", "ref", "reference"),
    "payee": ("payee_or_source", "payee", "source", "party", "counterparty"),
    "description": ("description", "particulars", "details", "narrative", "counterparty / narrative", "memo"),
    "type": ("type",),
    "amount": ("amount",),
    "inflow": ("inflow", "receipts", "receipt", "money in"),
    "outflow": ("outflow", "disbursements", "disbursement", "money out"),
    "debit": ("debit", "withdrawal", "withdrawals"),
    "credit": ("credit", "deposit", "deposits"),
    "signed": ("signed amount", "net amount"),
    "balance": ("balance", "ledger balance", "running balance", "closing balance"),
}


def _norm(h: str) -> str:
    return " ".join(re.sub(r"\(.*?\)", "", h or "").strip().lower().split())


def _columns(headers: list[str]) -> dict[str, str]:
    """Which raw header holds each field this module reads."""
    found: dict[str, str] = {}
    norm = {_norm(h): h for h in headers}
    for field, names in COLUMNS.items():
        for n in names:
            if n in norm and norm[n] not in found.values():
                found[field] = norm[n]
                break
    return found


def _header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [h.strip() for h in next(csv.reader(f), [])]


def _csv_kind(path: Path) -> Optional[str]:
    cols = _columns(_header(path))
    if "date" not in cols:
        return None
    if ({"debit", "credit"} <= cols.keys() or "signed" in cols) and "balance" in cols:
        return "bank"
    if {"amount", "type"} <= cols.keys() or {"inflow", "outflow"} <= cols.keys():
        return "accounts"
    if {"debit", "credit"} <= cols.keys():
        return "bank"
    return None


def _rows(path: Path):
    """(line number, row keyed by field name) for each data row."""
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        headers = [h.strip() for h in next(reader, [])]
        cols = _columns(headers)
        index = {field: headers.index(raw) for field, raw in cols.items()}
        for i, row in enumerate(reader, start=2):          # line 1 is the header
            if not any(c.strip() for c in row):
                continue
            yield i, {field: (row[j].strip() if j < len(row) else "") for field, j in index.items()}


DATE_FORMATS = ("%Y-%m-%d", "%d-%b-%Y", "%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d")


def date_format(values: list[str]) -> str:
    """The one format that reads every date in a column. 03/04/2024 alone is ambiguous, so the
    whole column decides: a single 24/10/2023 settles it as day first. A column that both orders
    read is taken as month first (the order most exports use), and the README says so."""
    values = [v.strip() for v in values if v.strip()]
    for fmt in DATE_FORMATS:
        try:
            for v in values:
                datetime.strptime(v, fmt)
            return fmt
        except ValueError:
            continue
    raise ValueError(f"no known date format reads all of: {values[:3]}...")


def _load_accounts(path: Path, rel: str, m: Matter) -> None:
    rows = list(_rows(path))
    fmt = date_format([r["date"] for _, r in rows])
    for i, row in rows:
        ref = row.get("id", "")
        payee = row.get("payee", "")
        desc = row.get("description", "")
        if "inflow" in row or "outflow" in row:
            inflow, outflow = money(row.get("inflow", "")), money(row.get("outflow", ""))
            if not inflow and not outflow:
                continue
            direction, amount = ("in", inflow) if inflow else ("out", outflow)
        else:
            direction = "in" if row["type"].lower().startswith(("receipt", "in", "credit")) else "out"
            amount = money(row["amount"])
        m.accounts.append(Txn(
            id=ref or f"line {i}", date=datetime.strptime(row["date"], fmt).date(),
            direction=direction,
            description=f"{payee} - {desc}" if payee and payee.lower() not in desc.lower() else desc,
            amount=amount, doc=rel, locator=f"row {ref}" if ref else f"line {i}"))


def _load_bank(path: Path, rel: str, m: Matter) -> None:
    m.bank_doc = rel
    rows = list(_rows(path))
    fmt = date_format([r["date"] for _, r in rows])
    dated = [(datetime.strptime(r["date"], fmt).date(), i, r) for i, r in rows]
    if len(dated) > 1 and dated[0][0] > dated[-1][0]:       # newest first: read it oldest first
        dated.reverse()
    for d, i, row in dated:
        if row.get("balance"):
            m.bank_closing, m.bank_closing_line = money(row["balance"]), f"line {i}"
        if "signed" in row:
            signed = money(row["signed"])
            debit, credit = (-signed, Decimal(0)) if signed < 0 else (Decimal(0), signed)
        else:
            debit, credit = money(row.get("debit", "")), money(row.get("credit", ""))
        if not debit and not credit:          # an opening-balance or memo line: no money moved
            continue
        amount = debit if debit else credit
        m.bank.append(Txn(
            id=f"{d.isoformat()}:{amount:.2f}", date=d, direction="out" if debit else "in",
            description=row.get("description", "") or row.get("payee", ""), amount=amount, doc=rel,
            locator=f"line {i}"))


def money(s: str) -> Decimal:
    s = s.replace("$", "").replace(",", "").replace("+", "").strip()
    if s.startswith("(") and s.endswith(")"):          # (1,200.00) written for a negative amount
        s = "-" + s[1:-1]
    return Decimal(s or "0")


def parse_date(s: str) -> date:
    return datetime.strptime(s.strip(), "%Y-%m-%d").date()


MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
LONG_DATE = re.compile(rf"\b({MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})\b|\b(\d{{1,2}})\s+({MONTHS})\s+(\d{{4}})\b")


def find_date(text: str) -> Optional[date]:
    """The first date in a line of text, written as 2025-01-17, January 17, 2025 or 17 January 2025."""
    iso, long_ = ISO_DATE.search(text), LONG_DATE.search(text)
    if iso and (not long_ or iso.start() < long_.start()):
        return parse_date(iso.group(1))
    if long_:
        g = long_.groups()
        month, day, year = (g[0], g[1], g[2]) if g[0] else (g[4], g[3], g[5])
        return datetime.strptime(f"{month} {int(day)} {year}", "%B %d %Y").date()
    return None


def _read_text(path: Path) -> list[str]:
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader  # optional dependency
        except ImportError as e:
            raise RuntimeError(f"{path.name}: install pypdf to read PDFs") from e
        text = "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
        return text.splitlines()
    return path.read_text(encoding="utf-8").splitlines()


REPRINT = re.compile(r"reprint|reproduc|copy (made|printed)", re.I)


# Labels of date lines that are not the document's own date.
OTHER_DATES = re.compile(r"reprint|reproduc|copy (made|printed)|signed|filed|death|due|birth|closing|period", re.I)


def _date_label(line: str) -> str:
    """The label of a 'Label: value' header line, lower-cased ('' if the line is not one)."""
    head, sep, _ = line.partition(":")
    return head.strip().lower() if sep and len(head) <= 40 else ""


# Several "Label: value" pairs can share a line ("STATEMENT OF ACCOUNT: MAB-1   DATE: May 1, 2025",
# "Date: July 24, 2024 | Receipt No.: 55"). Split before a later label, or at a "|".
PAIRS = re.compile(r"\s{2,}(?=[A-Za-z][A-Za-z .]*:)|\s*\|\s*")


def _doc_date(lines: list[str]) -> Optional[date]:
    """The document's own date: a header line labelled with "date" ('Date:', 'Date of Notice:',
    'Form Date:'). Lines for other dates are skipped, a reprint above all. A copy of a notice
    reprinted in July is still a notice issued in December, and reading the reprint date as the
    issue date would hide exactly the contradiction the timeline check exists to find."""
    for line in lines[:15]:
        if REPRINT.search(line):
            continue
        for part in PAIRS.split(line.strip()):
            label = _date_label(part) or (part.lower().split()[0] if part.lower().startswith("date") else "")
            if "date" in label and not OTHER_DATES.search(label):
                d = find_date(part)
                if d:
                    return d
    return None


def _reprint_date(lines: list[str]) -> Optional[date]:
    for line in lines[:15]:
        if REPRINT.search(line):
            d = find_date(line)
            if d:
                return d
    return None


def load_matter(root: str | Path) -> Matter:
    root = Path(root)
    m = Matter(root=str(root))
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = str(path.relative_to(root))
        name, suffix = path.name.lower(), path.suffix.lower()

        kind = _csv_kind(path) if suffix == ".csv" else None
        if kind == "accounts":
            _load_accounts(path, rel, m)

        elif kind == "bank":
            _load_bank(path, rel, m)

        elif suffix == ".txt" and "accounts_summary" in name:
            for i, line in enumerate(_read_text(path), start=1):
                low = line.lower()
                for label, key in SUMMARY_KEYS.items():
                    if key not in m.summary and label.search(low):
                        found = MONEY.search(line)
                        if found:
                            m.summary[key] = (money(found.group(1)), Evidence(rel, f"line {i}", line.strip()))

        elif suffix in (".txt", ".md", ".pdf"):
            lines = _read_text(path)
            m.texts.append(TextDoc(name=rel, lines=lines,
                                   doc_type=classify_doc(rel, lines), date=_doc_date(lines),
                                   reprinted=_reprint_date(lines)))
    return m
