"""Tests for the human review layer: the triage package and the reconciler's adapter to it."""
import csv
import json
import re
import subprocess
import sys
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import triage  # noqa: E402
from evals.run_eval import load_truth  # noqa: E402
from make_demo import build  # noqa: E402
from reconciler.agent import Investigation  # noqa: E402
from reconciler.catalog import CATALOG  # noqa: E402
from reconciler.checks import REGISTRY, run_all  # noqa: E402
from reconciler.ingest import load_matter  # noqa: E402
from reconciler.models import Evidence  # noqa: E402
from reconciler import intake  # noqa: E402
from reconciler.triage_report import PLAYBOOK, build as build_triage, known_types_without_steps  # noqa: E402
from triage import memo, playbook, render, signoff  # noqa: E402


def fill(sheet: Path, rows: dict[str, tuple[str, str]]) -> None:
    """Fill in a sign-off sheet: {item id: (reviewer, decision)}."""
    with sheet.open(newline="", encoding="utf-8") as fh:
        data = list(csv.DictReader(fh))
    for row in data:
        if row["id"] in rows:
            row["reviewer"], row["decision"] = rows[row["id"]]
            row["date"] = "2026-12-17"
    with sheet.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=signoff.COLUMNS)
        w.writeheader()
        w.writerows(data)


class Triage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        build(cls.tmp.name)
        cls.matter = load_matter(cls.tmp.name)
        cls.findings = run_all(cls.matter)
        truth = load_truth()
        cls.truth = truth
        # a perfect investigation: every decoy explained, every real problem stands
        cls.invs = [Investigation(f.type, f.key, "explained" if truth[(f.type, f.key)] == "decoy" else "stands",
                                  "because", [Evidence("bank_statement.csv", "line 10", "x")],
                                  checks={"runs": ["explained"] * 3, "review": {"confirmed": True}}
                                  if truth[(f.type, f.key)] == "decoy" else {})
                    for f in cls.findings]
        cls.before = build_triage(cls.matter, cls.findings, None, "Demo", answers=None)
        cls.after = build_triage(cls.matter, cls.findings, cls.invs, "Demo", answers=None)
        cls.with_intake = build_triage(cls.matter, cls.findings, None, "Demo")

    # --- the adapter ---------------------------------------------------------------------------

    def test_every_finding_type_says_what_to_verify(self):
        self.assertEqual(known_types_without_steps(), [])
        self.assertEqual(set(PLAYBOOK) - set(CATALOG), set(), "playbook names a type the tool never raises")

    def test_verify_steps_describe_documents_not_people(self):
        banned = re.compile(r"\b(fraud|theft|steal|stole|hid|hidden|lied|lie|dishonest|misappropriat)", re.I)
        for t, entry in PLAYBOOK.items():
            for s in [entry.why, *entry.verify]:
                self.assertIsNone(banned.search(s), f"{t}: {s}")

    def test_reports_are_valid(self):
        self.assertEqual(triage.validate(self.before), [])
        self.assertEqual(triage.validate(self.after), [])

    def test_every_finding_has_an_item_numbered_as_in_the_lawyers_report(self):
        flags = [i for i in self.before.items if i.result != "pass" and "intake" not in i.tags]
        self.assertEqual([i.id for i in flags], [str(n) for n in range(1, len(self.findings) + 1)])
        self.assertEqual([i.title for i in flags], [f.title for f in self.findings])

    def test_red_comes_first_then_amber_then_green(self):
        order = [triage.model.RISK_ORDER[i.risk] for i in self.after.triaged()]
        self.assertEqual(order, sorted(order))

    def test_every_item_says_why_it_is_at_its_level(self):
        for i in self.after.items:
            if i.result != "pass":
                self.assertTrue(i.risk_reason, i.id)

    def test_large_counted_amounts_and_document_problems_are_red(self):
        red = {i.title for i in self.before.items if i.risk == "red"}
        self.assertTrue(any("T3 trust returns" in t for t in red))
        self.assertTrue(any("$412,000.00" in t for t in red))
        # a total that does not add up is a symptom of items listed elsewhere: not first in line
        symptom = next(i for i in self.before.items if "arithmetic_error" in i.tags)
        self.assertEqual(symptom.risk, "amber")

    def test_playbook_can_pin_a_type_to_red_or_cap_it_at_amber(self):
        book = {t: playbook.Entry(t, verify=e.verify) for t, e in PLAYBOOK.items()}
        book["clearance_delay"].priority = "red"
        book["letter_vs_records"].priority = "amber"
        r = build_triage(self.matter, self.findings, None, "Demo", book=book, answers=None)
        tagged = lambda t: next(i for i in r.items if t in i.tags)  # noqa: E731
        self.assertEqual(tagged("clearance_delay").risk, "red")
        self.assertEqual(tagged("letter_vs_records").risk, "amber")
        self.assertIn("playbook", tagged("letter_vs_records").risk_reason)

    def test_playbook_reads_a_spreadsheet_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "book.csv"
            p.write_text("\ufefftype,label,priority,why,verify 1,verify 2,verify 3\n"
                         "# a comment,,,,,,\n"
                         "missing_document,Doc,RED,Filing deadlines run from it,Look for it,,Ask for it\n",
                         encoding="utf-8")
            book = playbook.load(p)
            self.assertEqual(list(book), ["missing_document"])
            self.assertEqual(book["missing_document"].priority, "red")
            self.assertEqual(book["missing_document"].verify, ["Look for it", "Ask for it"])
            p.write_text("type,priority\nx,urgent\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                playbook.load(p)

    def test_explained_items_are_green_and_show_the_explanation(self):
        cleared = [i for i in self.after.items if i.result == "cleared"]
        self.assertEqual(len(cleared), sum(1 for v in self.truth.values() if v == "decoy"))
        for i in cleared:
            self.assertEqual(i.risk, "green")
            self.assertIn("3 of 3 runs", i.basis_detail)
            self.assertIn(("bank_statement.csv", "line 10"), [(e.doc, e.locator) for e in i.evidence])
        self.assertFalse(any(i.result == "cleared" for i in self.before.items))

    def test_judgment_questions_show_they_were_routed_by_rule(self):
        invs = [Investigation(f.type, f.key, "needs_human", "",
                              note="routed to a lawyer by rule: this turns on judgment, not on the documents")
                for f in self.findings if f.type == "compensation_review"]
        r = build_triage(self.matter, self.findings, invs, "Demo", answers=None)
        comp = next(i for i in r.items if "compensation_review" in i.tags)
        self.assertEqual(comp.basis, "rule")

    def test_clean_control_is_all_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            build(tmp, seeded=False, decoys=False)
            m = load_matter(tmp)
            r = build_triage(m, run_all(m), None, "Clean")
            self.assertEqual({i.result for i in r.items if "intake" not in i.tags}, {"pass"})
            self.assertEqual(len([i for i in r.items if i.result == "pass"]), len(REGISTRY))
            # no intake form: one note saying so, and nothing to sign off
            self.assertEqual([(i.id, i.result) for i in r.items if "intake" in i.tags], [("Q0", "info")])
            self.assertTrue(signoff.status(r)["complete"])

    # --- the intake questionnaire -------------------------------------------------------------

    def test_intake_questions_load_and_are_neutral(self):
        qs = intake.load_questions()
        self.assertGreaterEqual(len(qs), 8)   # the published set is a short illustrative one
        banned = re.compile(r"\b(fraud|theft|steal|stole|hid|hidden|lied|dishonest|misappropriat|cherry)", re.I)
        for q in qs:
            for text in [q.question, q.why, *q.verify]:
                self.assertIsNone(banned.search(text), f"{q.id}: {text}")

    def test_unanswered_red_questions_are_red_and_answers_of_concern_are_flagged(self):
        by = {i.id: i for i in self.with_intake.items}
        self.assertEqual(by["Q-inventory"].risk, "red")                       # blank
        self.assertTrue(by["Q-inventory"].title.startswith("Not yet answered"))
        self.assertTrue(by["Q-poa"].title.startswith("Not yet confirmed"))   # "unknown"
        self.assertEqual((by["Q-joint_assets"].result, by["Q-joint_assets"].risk), ("flag", "red"))
        self.assertEqual(by["Q-life_interest"].result, "pass")                # "no" is not a concern
        self.assertEqual(by["Q-will_and_codicils"].result, "pass")            # flag_if is "no"; answer "yes"
        self.assertIn("bank_statement.csv", [e.doc for e in by["Q-payments_to_trustee"].evidence])
        self.assertEqual(triage.validate(self.with_intake), [])

    def test_intake_never_changes_what_the_checks_find(self):
        without = [i for i in self.with_intake.items if "intake" not in i.tags]
        self.assertEqual([(i.id, i.title) for i in without], [(i.id, i.title) for i in self.before.items if "intake" not in i.tags])

    def test_materiality_answer_sets_the_red_threshold(self):
        answers = intake.load_answers(self.tmp.name)
        answers["materiality"].answer = "$15,000"
        r = build_triage(self.matter, self.findings, None, "Demo", answers=answers)
        comp = next(i for i in r.items if "compensation_review" in i.tags)    # $14,723.25
        self.assertEqual(comp.risk, "amber")
        self.assertIn("$15,000", comp.risk_reason)
        self.assertIn("Acting for: Residuary beneficiary", r.scope)

    def test_a_non_number_materiality_is_an_open_question(self):
        answers = intake.load_answers(self.tmp.name)
        answers["materiality"].answer = "about five grand"
        r = build_triage(self.matter, self.findings, None, "Demo", answers=answers)
        self.assertEqual(next(i for i in r.items if i.id == "Q-materiality").result, "flag")

    def test_blank_form_has_every_question_and_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = intake.write_blank(tmp)
            answers = intake.load_answers(tmp)
            self.assertEqual(set(answers), {q.id for q in intake.load_questions()})
            self.assertTrue(all(a.answer == "" for a in answers.values()))
            with self.assertRaises(FileExistsError):
                intake.write_blank(tmp)
            self.assertTrue(path.exists())

    # --- the one-page memo ----------------------------------------------------------------------

    def test_memo_stays_short_however_many_items(self):
        self.assertLess(memo.words(self.with_intake), 520)
        many = triage.Report.from_dict(json.loads(self.with_intake.to_json()))
        many.items = many.items * 1 + [triage.Item(f"X{k}", "c", "t", "flag", "red", verify=["v"],
                                                    evidence=[triage.Evidence("d", "l")], category=f"Cat {k}")
                                       for k in range(200)]
        self.assertLess(memo.words(many), 560)

    def test_memo_names_the_first_red_items_and_the_headline(self):
        text = memo.markdown(self.with_intake)
        first = next(i for i in self.with_intake.triaged() if i.risk == "red" and "question" not in i.tags)
        self.assertIn(f"item {first.id}", text)
        self.assertIn("not a calculation of loss", text)
        self.assertIn("Open questions", text)
        self.assertIsNone(re.search(r"\b(fraud|theft|dishonest)", text, re.I))

    def test_memo_for_a_clean_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            build(tmp, seeded=False, decoys=False)
            m = load_matter(tmp)
            text = memo.markdown(build_triage(m, run_all(m), None, "Clean"))
            self.assertIn("No discrepancies were found", text)
            self.assertIn("raised no matters", text)

    # --- the format ----------------------------------------------------------------------------

    def test_json_round_trip(self):
        again = triage.Report.from_dict(json.loads(self.after.to_json()))
        self.assertEqual(again, self.after)
        self.assertEqual(again.fingerprint(), self.after.fingerprint())

    def test_schema_matches_the_dataclasses(self):
        schema = json.loads((ROOT / "triage" / "schema.json").read_text())
        self.assertEqual(set(schema["$defs"]["item"]["properties"]), {f.name for f in fields(triage.Item)})
        self.assertEqual(set(schema["properties"]), {f.name for f in fields(triage.Report)})
        self.assertEqual(set(schema["$defs"]["item"]["properties"]["result"]["enum"]), set(triage.RESULTS))
        self.assertEqual(set(schema["$defs"]["item"]["properties"]["risk"]["enum"]), set(triage.RISKS))
        self.assertEqual(set(schema["$defs"]["item"]["properties"]["basis"]["enum"]), set(triage.BASES))

    def test_validate_catches_a_flag_without_evidence_or_steps(self):
        bad = triage.Report("t", "1", "s", "now", [triage.Item("1", "c", "t", "flag", "green")])
        errors = " ".join(triage.validate(bad))
        self.assertIn("must cite evidence", errors)
        self.assertIn("what to verify", errors)
        self.assertIn("cannot be green", errors)

    # --- sign-off and the audit record ---------------------------------------------------------

    def test_sign_off_round_trip_and_status(self):
        with tempfile.TemporaryDirectory() as out:
            sheet = signoff.sheet(self.after, Path(out) / "signoff.csv")
            st = signoff.status(self.after, signoff.load(self.after, sheet))
            self.assertEqual(st["reviewed"], 0)
            self.assertTrue(st["red_open"])
            red = {i: ("JG", "confirmed") for i in st["red_open"]}
            fill(sheet, red)
            signs = signoff.load(self.after, sheet)
            st = signoff.status(self.after, signs)
            self.assertEqual(st["red_open"], [])
            self.assertEqual(st["reviewed"], len(red))
            page = render.html(self.after, signs)
            self.assertIn("reviewed by JG on 2026-12-17", page)

    def test_a_sheet_cannot_be_applied_to_a_changed_report(self):
        with tempfile.TemporaryDirectory() as out:
            sheet = signoff.sheet(self.after, Path(out) / "signoff.csv")
            changed = triage.Report.from_dict(json.loads(self.after.to_json()))
            changed.items[0].title += " (edited)"
            self.assertNotEqual(changed.fingerprint(), self.after.fingerprint())
            with self.assertRaises(signoff.FingerprintMismatch):
                signoff.load(changed, sheet)

    def test_a_decision_needs_a_reviewer(self):
        with tempfile.TemporaryDirectory() as out:
            sheet = signoff.sheet(self.after, Path(out) / "signoff.csv")
            first = signoff.needs_review(self.after)[0].id
            fill(sheet, {first: ("", "confirmed")})
            with self.assertRaises(ValueError):
                signoff.load(self.after, sheet)

    def test_cli_status_gates_on_red_items(self):
        with tempfile.TemporaryDirectory() as out:
            out = Path(out)
            (out / "triage.json").write_text(self.after.to_json(), encoding="utf-8")
            run = lambda *a: subprocess.run([sys.executable, "-m", "triage", *a], cwd=ROOT,  # noqa: E731
                                            capture_output=True, text=True)
            self.assertEqual(run("validate", str(out / "triage.json")).returncode, 0)
            self.assertEqual(run("sheet", str(out / "triage.json"), "--out", str(out / "s.csv")).returncode, 0)
            self.assertEqual(run("status", str(out / "triage.json"), "--signoff", str(out / "s.csv")).returncode, 1)
            red = signoff.status(self.after)["red_open"]
            fill(out / "s.csv", {i: ("JG", "confirmed") for i in red})
            self.assertEqual(run("status", str(out / "triage.json"), "--signoff", str(out / "s.csv")).returncode, 0)
            done = run("render", str(out / "triage.json"), "--out", str(out), "--signoff", str(out / "s.csv"))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("Check these first", (out / "review_triage.html").read_text())

    def test_html_lists_red_items_before_amber_in_the_page(self):
        page = render.html(self.before)
        first_red = next(i for i in self.before.triaged() if i.risk == "red")
        first_amber = next(i for i in self.before.triaged() if i.risk == "amber")
        self.assertLess(page.index(f"id='{first_red.id}'"), page.index(f"id='{first_amber.id}'"))


if __name__ == "__main__":
    unittest.main()
