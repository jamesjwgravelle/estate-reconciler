"""The intake questionnaire: what a person establishes before, and alongside, the checks.

The questions live in intake_questions.csv beside this file, written by a lawyer (who the
client is, which governing documents are in hand, the will's terms, and the questions the
documents alone cannot answer: joint assets, transfers before death, who lived in the house).

For a matter, `python -m reconciler intake <matter>` writes a blank intake.csv into the matter
folder. A person fills in the answer column, and where the answer came from. Then every report
build reads it:

  * an unanswered question, or one answered "unknown", becomes an open item at the question's
    priority. "Not yet confirmed" is a finding too: a red question left blank sits in the
    "check these first" list next to the dollar findings;
  * an answer that raises a concern (e.g. "yes" to joint accounts with the executor) becomes
    an open item, with the question's steps to verify;
  * any other answer is recorded as a pass.

Answers never change what the checks find. Two of them shape the report: `materiality` sets the
dollar level for red, and `role` is shown in the scope.

The model is never asked to answer these. They are a person's statements about the file.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import triage

# The published intake_questions.csv is a short illustrative version. A working copy kept beside it as
# intake_questions.private.csv (never committed) is used instead when present.
QUESTIONS_PATH = next(p for p in (Path(__file__).with_name("intake_questions.private.csv"),
                          Path(__file__).with_name("intake_questions.csv")) if p.exists())
FORM_NAME = "intake.csv"
FORM_COLUMNS = ["id", "section", "question", "answer", "source", "note", "answered_by", "date"]
KINDS = ("yesno", "text", "amount", "date")
UNKNOWN = {"", "unknown", "?", "not known", "unsure", "tbd"}
YES, NO = {"yes", "y", "true"}, {"no", "n", "false"}


@dataclass
class Question:
    id: str
    section: str
    question: str
    kind: str = "yesno"
    flag_if: str = ""
    priority: str = "amber"
    why: str = ""
    verify: list[str] = field(default_factory=list)


@dataclass
class Answer:
    id: str
    answer: str
    source: str = ""
    note: str = ""
    answered_by: str = ""
    date: str = ""
    row: int = 0


def load_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    out, seen = [], set()
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        steps = [c for c in reader.fieldnames or [] if c.strip().lower().startswith("verify")]
        for n, row in enumerate(reader, start=2):
            qid = (row.get("id") or "").strip()
            if not qid or qid.startswith("#"):
                continue
            q = Question(qid, (row.get("section") or "").strip(), (row.get("question") or "").strip(),
                         (row.get("kind") or "yesno").strip().lower(), (row.get("flag_if") or "").strip().lower(),
                         (row.get("priority") or "amber").strip().lower(), (row.get("why") or "").strip(),
                         [row[c].strip() for c in steps if (row.get(c) or "").strip()])
            if q.kind not in KINDS:
                raise ValueError(f"{path}, row {n}: kind {q.kind!r} is not one of {KINDS}")
            if q.priority not in ("red", "amber"):
                raise ValueError(f"{path}, row {n}: priority must be red or amber")
            if q.flag_if and q.kind != "yesno":
                raise ValueError(f"{path}, row {n}: flag_if only applies to yesno questions")
            if qid in seen:
                raise ValueError(f"{path}, row {n}: question id {qid!r} appears twice")
            seen.add(qid)
            out.append(q)
    return out


def write_blank(matter_root: str | Path, questions: list[Question] | None = None) -> Path:
    path = Path(matter_root) / FORM_NAME
    if path.exists():
        raise FileExistsError(f"{path} already exists; it is not overwritten")
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(FORM_COLUMNS)
        for q in questions or load_questions():
            w.writerow([q.id, q.section, q.question, "", "", "", "", ""])
    return path


def load_answers(matter_root: str | Path) -> dict[str, Answer] | None:
    """The filled-in form, or None if the matter has none."""
    path = Path(matter_root) / FORM_NAME
    if not path.exists():
        return None
    out = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for n, row in enumerate(csv.DictReader(fh), start=2):
            qid = (row.get("id") or "").strip()
            if qid:
                out[qid] = Answer(qid, (row.get("answer") or "").strip(), (row.get("source") or "").strip(),
                                  (row.get("note") or "").strip(), (row.get("answered_by") or "").strip(),
                                  (row.get("date") or "").strip(), n)
    return out


def _amount(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace("$", "").replace(",", "").strip())
    except InvalidOperation:
        return None


def materiality(answers: dict[str, Answer] | None) -> Decimal | None:
    a = (answers or {}).get("materiality")
    return _amount(a.answer) if a and a.answer.lower() not in UNKNOWN else None


def role(answers: dict[str, Answer] | None) -> str:
    a = (answers or {}).get("role")
    return a.answer if a and a.answer.lower() not in UNKNOWN else ""


def items(answers: dict[str, Answer] | None, questions: list[Question] | None = None) -> list[triage.Item]:
    """One triage item per question. With no intake form at all, a single note saying so."""
    questions = questions or load_questions()
    if answers is None:
        return [triage.Item(
            id="Q0", check="Intake questionnaire", title="No intake questionnaire has been filled in for this matter",
            result="info", risk="amber", basis="rule", category="Intake questionnaire", tags=["intake"],
            risk_reason=f"{sum(q.priority == 'red' for q in questions)} of the {len(questions)} intake questions are "
                        "red when unanswered",
            why="The checks read only the documents. The intake questions cover what the documents cannot show "
                "(who the client is, joint assets, transfers before death, occupancy).",
            verify=["Run: python -m reconciler intake <matter folder>, then fill in intake.csv."])]

    out = []
    for q in questions:
        a = answers.get(q.id)
        given = a.answer if a else ""
        where = triage.Evidence(FORM_NAME, f"row {a.row}" if a else "(question missing from the form)",
                                f"{q.question} Answer: {given or '(blank)'}")
        sources = [where] + ([triage.Evidence(a.source, "as cited in the intake form", "")] if a and a.source else [])
        base = dict(id=f"Q-{q.id}", check=f"Intake: {q.section}", category="Intake questionnaire", basis="rule",
                    tags=["intake", "question", q.id])
        signed = f" Answered by {a.answered_by}{' on ' + a.date if a.date else ''}." if a and a.answered_by else ""
        note = f" Note: {a.note}" if a and a.note else ""

        bad_amount = q.kind == "amount" and given.lower() not in UNKNOWN and _amount(given) is None
        if given.lower() in UNKNOWN or bad_amount:
            out.append(triage.Item(
                **base, title=("Not yet confirmed: " if given else "Not yet answered: ") + q.question,
                result="flag", risk=q.priority, why=(q.why + note).strip(), verify=q.verify or ["Answer the question."],
                evidence=[where], risk_reason=f"an open intake question the questionnaire rates {q.priority}"
                + (" (the answer is not a dollar amount)" if bad_amount else "")))
        elif q.flag_if and given.lower() in (YES if q.flag_if in YES else NO if q.flag_if in NO else {q.flag_if}):
            out.append(triage.Item(
                **base, title=f"{q.question} Answer: {given}", result="flag", risk=q.priority,
                why=(q.why + note + signed).strip(), verify=q.verify or ["Follow up on the answer."], evidence=sources,
                risk_reason=f"the answer is one the questionnaire marks for follow-up, at {q.priority}"))
        else:
            out.append(triage.Item(**base, title=f"Answered: {given}", result="pass", risk="green",
                                   why=(note + signed).strip(), evidence=sources))
    return out
