# triage: a human review layer for AI-assisted checking tools

A tool runs its checks. This package turns the results into a report a person can work
through quickly and sign off: **red items first**, each with why it was flagged, what to
verify and in what order, the evidence (document and page or line), and whether code, a
model or a fixed rule reached the result. It also writes a sign-off sheet, and the signed
sheet turns the report into an audit record of who reviewed which flag and what they decided.

It knows nothing about estates, contracts or permits. Each tool supplies a small adapter that
converts its own findings into the common format. It uses only the Python standard library,
so it can be lifted into its own repository unchanged.

## The pieces

| File | What it does |
|---|---|
| `model.py` | The common format: `Report` of `Item`s, `validate()`, `fingerprint()`, triage order |
| `schema.json` | The same format as JSON Schema, for tools not written in Python |
| `playbook.py` | Reads a review playbook: a spreadsheet, written by a person, of what to verify for each kind of finding |
| `render.py` | The triage report as HTML (prints cleanly) and Markdown |
| `memo.py` | The same items as a one-page prose memo, written by code (no model), every list capped so it fits a page |
| `signoff.py` | The sign-off sheet (CSV), reading it back, and review status |
| `__main__.py` | `python -m triage validate / render / sheet / status` |

## The format, in one item

```jsonc
{
  "id": "14",
  "check": "Accounts against the bank record, entry by entry",
  "title": "No bank transaction supports accounts entry D-04 ($8,450.00)",
  "result": "flag",              // flag | cleared | pass | info
  "risk": "red",                 // red | amber | green
  "risk_reason": "$8,450.00 is added to the amount in question, at or above the $5,000 threshold",
  "why": "The accounts list this item but no corresponding movement appears in the bank record.",
  "verify": ["Search the bank record for a payment of this amount on other dates ...", "..."],
  "evidence": [{"doc": "accounts.csv", "locator": "row D-04", "quote": "..."}],
  "basis": "code",               // code | model | code+model | rule
  "basis_detail": "found by code; not yet investigated",
  "amount": "8450.00",
  "confidence": null,            // only where the tool has a real measure
  "second_opinion": null         // a second model or person: agree | disagree | unsure
}
```

Rules `validate()` enforces: a flag or a cleared item must cite evidence; a flag must say
what to verify; an open flag is never green; ids are unique.

## Who writes what

- **Code** decides the result and the risk level, from rules written down in the adapter, and
  says why in `risk_reason`. A model never sets the risk.
- **A person** writes the playbook: what to verify for each kind of finding, why it matters,
  and whether a kind of item is always red (a key filing detail) or never above amber. It is a
  CSV that opens in Excel or LibreOffice Calc.
- **A person** signs off every red and amber item, and spot-checks anything the tool cleared.

## Sign-off and the audit trail

```
python -m triage sheet  out/triage.json --out out/signoff.csv     # blank sheet, red first
# fill in reviewer, decision (confirmed | cleared | escalated | n/a), date, note
python -m triage status out/triage.json --signoff out/signoff.csv # exit 1 while any red item is open
python -m triage render out/triage.json --out out --signoff out/signoff.csv   # the signed record
```

Each sheet row carries the report's fingerprint (a hash of every item). A sheet filled in
against one version of a report is refused for any other version, so a decision can never
end up attached to an item that has since changed. `status` exits with code 1 while a red
item is unreviewed, so it can gate a later step (sending a letter, filing a document).

## Adding a tool

Write an adapter that builds a `triage.Report` from the tool's results (the reconciler's is
`reconciler/triage_report.py`, about 200 lines including its risk rules), and a playbook CSV
for its finding types. Everything else is shared.

## Not built yet

- **A second-model judge.** A different local model reads each red and amber item with its
  evidence and records `second_opinion` (agree, disagree, unsure, with a reason). The field and
  its rendering exist; the judge does not. It should only ever add a note for the reviewer,
  never change an item's risk or result.
- Adapters for permitkit (requirements present, partial, absent, with page citations) and for
  the RAG pipeline (answers with retrieval scores).
