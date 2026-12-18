"""Turn narrative documents into checkable statements.

This layer is rule-based on purpose: it is fast, free, reproducible, and gives the evals a
fixed baseline. An LLM extractor can be dropped in behind the same `statements()` interface
and scored against the same ground truth (see README, "Roadmap").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterator, Optional

from .models import Evidence, TextDoc

# Document types we know how to recognise, both as produced documents and as references in letters.
DOC_TYPES: dict[str, tuple[str, re.Pattern]] = {
    "will": ("the Will", re.compile(r"\blast will\b|\bcopy of the will\b", re.I)),
    "t3_return": ("T3 trust returns", re.compile(r"\bT3\b|\btrust (income tax )?returns?\b", re.I)),
    "notice_of_assessment": ("CRA Notice of Assessment", re.compile(r"\bnotices? of assessment\b", re.I)),
    # CRA's form TX19 is titled "Asking for a Clearance Certificate".
    "clearance_application": ("application for a clearance certificate",
                              re.compile(r"\bapplication for (a )?clearance certificate\b|\bclearance (certificate )?"
                                         r"application\b|\basking for a clearance certificate\b|\bTX19\b", re.I)),
    "notice_of_reassessment": ("CRA Notice of Reassessment", re.compile(r"\bnotices? of reassessment\b", re.I)),
    "clearance_certificate": ("CRA Clearance Certificate", re.compile(r"\bclearance certificate\b", re.I)),
    "inventory": ("inventory of estate assets", re.compile(r"\binventory\b", re.I)),
    "appraisal": ("property appraisal", re.compile(r"\bappraisal\b|\bvaluation report\b", re.I)),
    "statement_of_adjustments": ("statement of adjustments", re.compile(r"\bstatement of adjustments\b", re.I)),
    "statement_of_accounts": ("statement of accounts", re.compile(r"\bstatement of accounts\b", re.I)),
    "legal_invoice": ("legal invoice", re.compile(r"\binvoice\b", re.I)),
    "bank_records": ("bank records", re.compile(r"\bbank (statements?|records)\b", re.I)),
}

# "We are giving / will give you this document."
PROMISE = re.compile(r"\benclos|\battach|\bwill provide\b|\bwill be provided\b|\bwill forward\b|\bto follow\b", re.I)
# "We do not have this document yet."
PENDING = re.compile(
    r"\bstill waiting\b|\bawaiting\b|\bnot yet (been )?received\b|"
    r"\b(has|have) not (yet )?(been )?received\b", re.I)

MONEY = re.compile(r"\$\s*([0-9][0-9,]*(?:\.[0-9]{2})?)")
# A sentence ends at . ! or ? followed by space, but not after a common abbreviation ("Ltd.", "Mr.").
ABBREV = ("ltd", "inc", "co", "corp", "mr", "mrs", "ms", "dr", "st", "no", "jr", "sr", "e.g", "i.e", "etc", "llp")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _split_sentences(text: str) -> list[str]:
    out, cur = [], ""
    for piece in SENTENCE_END.split(text):
        cur = f"{cur} {piece}" if cur else piece
        last = cur.rstrip().rsplit(" ", 1)[-1].rstrip(".").lower()
        if not (cur.rstrip().endswith(".") and last in ABBREV):
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out
STOP = set("the and for from with that this was were has have had its into net per via".split())


def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3 and t not in STOP}


SALUTATION = re.compile(r"^\s*dear\b", re.I)

# Scan and fax framing that is not part of the document: "[SCAN-OCR 300DPI | PAGE 1 OF 2]",
# "=== PAGE BREAK ===", rules of = or -, "*** REPRINTED COPY ***", "--- END OF SCANNED PAGE ---".
FRAMING = re.compile(r"^\s*(\[.*\]|[=\-_*~#]{3,}.*|\*{3}.*|date reprinted\b.*)\s*$", re.I)


def content_lines(lines: list[str]) -> list[str]:
    """The document's own non-empty lines, without scan or fax framing."""
    return [ln for ln in lines if ln.strip() and not FRAMING.match(ln)]


def is_letter(lines: list[str]) -> bool:
    """Correspondence: a 'Dear ...' salutation, or both From: and To: header lines near the top."""
    head = [ln.strip().lower() for ln in lines[:20]]
    return any(SALUTATION.match(ln) for ln in head) or (
        any(ln.startswith("from:") for ln in head) and any(ln.startswith("to:") for ln in head))


def classify_doc(name: str, lines: list[str]) -> Optional[str]:
    """Classify a produced document from its file name and its title block only.
    (Letters mention many document types in their body; that must not count as producing them.
    For the same reason a letter is never classified, whatever its file name says: a letter
    called "cpa_t3_filing" encloses a T3 return, it is not one.)"""
    if is_letter(lines):
        return None
    # The title block: the first few lines of the document itself (a form's issuer often comes
    # before its title). The title decides; the file name is used only when the title names no
    # type, because names are abbreviated ("cra_noa_t3_2024" is a Notice of Assessment, not a T3).
    for probe in (" ".join(content_lines(lines)[:3]), name.replace("_", " ").replace("-", " ")):
        # A Notice of Assessment for a T3 return mentions both types; the one named first wins.
        hits = [(m.start(), key) for key, (_, p) in DOC_TYPES.items() if (m := p.search(probe))]
        if hits:
            return min(hits)[1]
    return None


@dataclass
class Statement:
    doc: TextDoc
    line_no: int
    text: str
    end_line: int = 0       # last line, when a sentence is wrapped over several lines

    def cite(self) -> Evidence:
        where = (f"lines {self.line_no}-{self.end_line}" if self.end_line > self.line_no
                 else f"line {self.line_no}")
        return Evidence(self.doc.name, where, self.text)

    def doc_types(self) -> list[str]:
        return [k for k, (_, p) in DOC_TYPES.items() if p.search(self.text)]

    def amounts(self) -> list[Decimal]:
        return [Decimal(m.replace(",", "")) for m in MONEY.findall(self.text)]


# A line that starts a new unit rather than continuing the sentence above it: a header
# ("Date: ...", "RE: ..."), a list item ("(a)", "1.", "-") or a line of capitals (a heading).
STARTS_UNIT = re.compile(r"^\s*(\(?[a-z0-9]{1,3}[.)]\s|[-*\u2022]\s|[A-Za-z][A-Za-z .'/]{0,30}:\s)", re.I)


def _units(lines: list[str]) -> Iterator[tuple[list[int], str]]:
    """Group hard-wrapped lines back into paragraphs. Yields (line number of each character, text)."""
    owner: list[int] = []
    buf = ""
    for i, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or STARTS_UNIT.match(raw) or (line.isupper() and len(line) > 3):
            if buf:
                yield owner, buf
            owner, buf = [], ""
            if not line:
                continue
        if buf:
            owner.append(i)
            buf += " "
        owner.extend([i] * len(line))
        buf += line
    if buf:
        yield owner, buf


def statements(doc: TextDoc) -> Iterator[Statement]:
    """Sentences of a narrative document, each tagged with the line(s) it comes from. Lines that
    were wrapped mid-sentence are joined first, so a sentence split over two lines is still read
    as one."""
    for owner, text in _units(doc.lines):
        pos = 0
        for sentence in _split_sentences(text):
            start = text.find(sentence, pos)
            pos = start + len(sentence)
            if sentence.strip():
                yield Statement(doc, owner[start], sentence.strip(), owner[max(start, pos - 1)])
