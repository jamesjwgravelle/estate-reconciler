"""A one-page memo: the triage report in prose, for a reader who prefers a short memo to a checklist.

It is written by code from the same items, not by a model, so it can say nothing the report
does not. It names at most five matters to look at first, summarises the rest by category,
lists the open questions, and points to the full report for the evidence. It stays on one
printed page by construction: every list in it is capped.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from html import escape

from .model import Report
from .signoff import SignOff, status

ORDINALS = ["first", "second", "third", "fourth", "fifth"]
NUMBERS = ["no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
TOP = 5            # matters named individually
GROUPS = 4         # categories named for the rest
QUESTIONS = 3      # open questions named individually


def _n(k: int) -> str:
    return NUMBERS[k] if k < len(NUMBERS) else str(k)


def _plural(k: int, one: str, many: str | None = None) -> str:
    return f"{_n(k)} {one if k == 1 else (many or one + 's')}"


def _cap(text: str) -> str:
    return text[0].upper() + text[1:]


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "?", "!")) else text + "."


def _lower_first(text: str) -> str:
    """Lower-case the first letter to use mid-sentence, unless it starts an acronym (CRA, T3)."""
    return text[0].lower() + text[1:] if len(text) > 1 and text[1].islower() else text


def _money(amount: str | None) -> str:
    return f"${float(amount):,.2f}" if amount else ""


def _list(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _headings(items: list) -> str:
    """'Legal fees charged to the estate (4), Timing (2) and two other headings'"""
    cats = Counter((i.category or i.check).split(" (")[0] for i in items)
    named = [f"{c} ({k})" for c, k in cats.most_common(GROUPS)]
    more = len(cats) - GROUPS
    if more > 0:
        return ", ".join(named) + f" and {_plural(more, 'other heading')}"
    return _list(named)


def paragraphs(r: Report, signoffs: dict[str, SignOff] | None = None) -> list[tuple[str, str]]:
    """(heading, paragraph) pairs. The HTML and Markdown versions both render these."""
    items = r.triaged()
    flags = [i for i in items if i.result == "flag"]
    findings = [i for i in flags if "question" not in i.tags]
    questions = [i for i in flags if "question" in i.tags]
    red = [i for i in findings if i.risk == "red"]
    amber = [i for i in findings if i.risk == "amber"]
    cleared = [i for i in items if i.result == "cleared"]
    st = status(r, signoffs or {})
    out: list[tuple[str, str]] = []

    bottom = (f"I reviewed {r.subject}. " + (_sentence(r.headline) + " " if r.headline else "")
              + (f"The review raised {_plural(len(findings), 'matter')} that need a person's attention, "
                 f"{_n(len(red)) if red else 'none'} of which I would look at first" if findings
                 else "The review raised no matters on the documents")
              + (f", and left {_plural(len(questions), 'question')} about the file open" if questions else "")
              + "." + (" None of this is a conclusion about anyone's conduct; each item is a point where the "
                       "documents disagree or are incomplete." if flags else ""))
    out.append(("In short", bottom))

    if red:
        parts = []
        for k, i in enumerate(red[:TOP]):
            money = _money(i.amount)
            amount = f" ({money})" if money and money not in i.title else ""
            step = f" First step: {_lower_first(_sentence(i.verify[0]))}" if i.verify else ""
            parts.append(f"{ORDINALS[k].capitalize()}, item {i.id}{amount}: {_lower_first(_sentence(i.title))}{step}")
        rest = len(red) - TOP
        if rest > 0:
            parts.append(f"The other {_plural(rest, 'urgent item')} fall under {_headings(red[TOP:])}.")
        out.append(("What to look at first", " ".join(parts)))

    if amber:
        total = sum(float(i.amount) for i in amber if i.amount and "not added to total" not in i.tags)
        out.append(("The rest", f"{_cap(_plural(len(amber), 'further matter'))} can be reviewed in the ordinary "
                    f"course, under {_headings(amber)}."
                    + (f" Together they account for {_money(str(total))} of the amount in question." if total else "")))

    if questions:
        named = "; ".join(f"\u201c{q.title.split(': ', 1)[-1]}\u201d" for q in questions[:QUESTIONS])
        red_q = sum(q.risk == "red" for q in questions)
        out.append(("Open questions", f"{_cap(_plural(len(questions), 'intake question'))} are unanswered or "
                    f"raise a concern, {_n(red_q)} of them important, including {named}. Until they are answered, "
                    "the review cannot rule out what the documents do not show."))

    tail = []
    if cleared:
        tail.append(f"The tool found an explanation in the file for {_plural(len(cleared), 'further item')}; "
                    "these are listed in the full report and should be spot-checked.")
    tail.append(f"{st['reviewed']} of {st['to_review']} items have been signed off so far." if st["reviewed"]
                else "No item has been signed off yet.")
    tail.append("The full review report sets out each item with its evidence and the steps to verify it.")
    out.append(("Next steps", " ".join(tail)))
    return out


CSS = """
@page{size:letter;margin:0.8in}
body{font:11pt/1.45 Georgia,'Times New Roman',serif;max-width:6.9in;margin:0.6in auto;color:#111}
.hdr{width:100%;border-collapse:collapse;border-bottom:2px solid #111;padding-bottom:6px;margin-bottom:14px;font-size:10.5pt}
.hdr td{padding:1px 14px 1px 0;vertical-align:top} .hdr td:first-child{font-weight:bold;width:4em}
h1{font-size:13pt;letter-spacing:.08em;text-transform:uppercase;margin:0 0 8px}
h2{font-size:11pt;margin:12px 0 2px} p{margin:0 0 6px}
.foot{margin-top:14px;border-top:1px solid #999;padding-top:4px;font-size:8.5pt;color:#555}
@media print{body{margin:0}}
"""


def html(r: Report, signoffs: dict[str, SignOff] | None = None, author: str = "") -> str:
    body = ["<h1>Memorandum</h1><table class='hdr'>",
            f"<tr><td>Re</td><td>{escape(_cap(r.subject))}: review of the file</td></tr>",
            f"<tr><td>Date</td><td>{date.today().strftime('%B %-d, %Y')}</td></tr>",
            *( [f"<tr><td>From</td><td>{escape(author)}</td></tr>"] if author else []),
            "</table>"]
    for head, text in paragraphs(r, signoffs):
        body.append(f"<h2>{escape(head)}</h2><p>{escape(text)}</p>")
    body.append(f"<div class='foot'>Draft prepared from the review report ({escape(r.tool)} {escape(r.tool_version)}, "
                f"report {r.fingerprint()}). Every statement here is drawn from that report; verify against it before relying on it.</div>")
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>Memo: {escape(r.subject)}</title>"
            f"<style>{CSS}</style></head><body>" + "\n".join(body) + "</body></html>")


def markdown(r: Report, signoffs: dict[str, SignOff] | None = None) -> str:
    out = [f"# Memorandum: {r.subject}", "", f"*{date.today().isoformat()} · draft from review report {r.fingerprint()}*", ""]
    for head, text in paragraphs(r, signoffs):
        out += [f"**{head}.** {text}", ""]
    return "\n".join(out)


def words(r: Report) -> int:
    return sum(len(t.split()) for _, t in paragraphs(r))


