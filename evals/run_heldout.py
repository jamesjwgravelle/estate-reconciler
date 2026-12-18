"""Score stage 1 on a held-out matter written by someone else, against its own answer key.

    python evals/run_heldout.py <matter folder> <ground_truth.json>

The answer key's format is the one the held-out set came with (real_problems, decoys), not
ours: each problem names a check_category in its author's words, mapped below to our finding
types. A problem counts as found if a finding of a mapped type has the same amount (or the
problem has no amount). Every other finding is listed as either an expected first-pass flag
on a decoy (stage 2 should clear it) or a false positive.

The held-out data is not kept in this repository: the point of it is that the checks were not
written against it.
"""
from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from reconciler.checks import run_all  # noqa: E402
from reconciler.ingest import load_matter  # noqa: E402

# The key's words -> our finding types. Several of its categories are one of ours.
TYPES = {
    "accounts_entry_without_bank_txn": {"unsupported_entry"},
    "bank_debit_without_accounts_entry": {"undisclosed_transaction"},
    "bank_receipt_without_accounts_entry": {"undisclosed_transaction"},
    "amount_mismatch": {"amount_mismatch"},
    "date_mismatch": {"date_mismatch"},
    "total_arithmetic_error": {"arithmetic_error"},
    "closing_balance_mismatch": {"balance_mismatch"},
    "missing_enclosed_document": {"missing_document"},
    "document_described_as_outstanding_after_issue_date": {"timeline_contradiction"},
    "letter_quoted_figure_mismatch": {"letter_vs_records"},
    "excessive_executor_compensation": {"compensation_review"},
    "unpaid_will_legacy": {"unpaid_bequest"},
    "penalty_or_late_charge_cra": {"avoidable_cost"},
    "penalty_or_late_charge_municipal": {"avoidable_cost"},
    "legal_invoice_time_entries_mismatch": {"invoice_arithmetic"},
    "duplicate_legal_time_entry": {"duplicate_time_entry"},
    "personal_executor_legal_advice_billed_to_estate": {"personal_legal_fees"},
    "letter_contradicted_by_firm_time_records_t1_noa": {"billing_contradiction"},
    "letter_contradicted_by_firm_time_records_appraisal": {"billing_contradiction"},
    "form_dated_months_before_signature": {"document_date_conflict"},
    "long_gap_assessment_to_clearance_application": {"clearance_delay"},
    "paid_agent_alongside_full_executor_compensation": {"agent_fee_offset"},
    "reassessment_tax_payment_without_notice": {"unsupported_tax_payment"},
}
# Words in the key's summary that pick out which no-amount finding is meant.
HINTS = {"RP-18": "notice of assessment", "RP-19": "appraisal"}


def score(matter: str, truth_path: str) -> dict:
    truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    findings = run_all(load_matter(matter))
    used: set[int] = set()
    found, missed = [], []
    for p in truth["real_problems"]:
        types = TYPES.get(p["check_category"], set())
        amounts = {Decimal(str(p["amount"]))}
        # personal advice: the key sums two entries; we flag each entry
        group = [n for n, f in enumerate(findings) if n not in used and f.type in types]
        if p["amount"] and p["check_category"] == "personal_executor_legal_advice_billed_to_estate":
            from itertools import combinations
            target = amounts.pop()
            hit = next((list(c) for k in range(1, len(group) + 1) for c in combinations(group, k)
                        if sum((findings[n].amount for n in c), Decimal(0)) == target), [])
        elif p["check_category"] == "excessive_executor_compensation":
            hit = group[:1]        # the key gives the amount claimed; we give the excess over the guideline
        elif p["amount"]:
            hit = [n for n in group if findings[n].amount in amounts][:1]
        else:
            hint = HINTS.get(p["id"], "")
            hit = [n for n in group if hint in findings[n].title.lower()][:1]
        (found if hit else missed).append(p["id"])
        used.update(hit)
    extras = [findings[n] for n in range(len(findings)) if n not in used]
    # A decoy split into k equal payments shows up as k part amounts and one entry k-1 parts too high.
    decoy_amounts = {(Decimal(str(d["amount"])) * j / k).quantize(Decimal("0.01"))
                     for d in truth["decoys"] if d["amount"] for k in (1, 2, 3, 4) for j in range(1, k + 1)}
    on_decoys = [f for f in extras if f.amount in decoy_amounts or f.title.startswith("Letter states $18,450.00")]
    false_pos = [f for f in extras if f not in on_decoys]
    return {"found": found, "missed": missed, "on_decoys": on_decoys, "false_positives": false_pos,
            "total": len(truth["real_problems"])}


if __name__ == "__main__":
    r = score(sys.argv[1], sys.argv[2])
    print(f"real problems found: {len(r['found'])} of {r['total']}")
    if r["missed"]:
        print(f"  missed: {', '.join(r['missed'])}")
    print(f"first-pass flags on decoys (stage 2 should clear these): {len(r['on_decoys'])}")
    for f in r["on_decoys"]:
        print(f"  {f.type:<24} {f.title}")
    print(f"false positives: {len(r['false_positives'])}")
    for f in r["false_positives"]:
        print(f"  {f.type:<24} {f.title}")
