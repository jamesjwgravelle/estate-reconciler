"""Matters laid out differently from the demo: other CSV headers, long-form dates, wrapped
letters, another invoice layout. All data here is invented for the test."""
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reconciler.extract import classify_doc, statements  # noqa: E402
from reconciler.ingest import find_date, load_matter  # noqa: E402
from reconciler.invoices import invoices  # noqa: E402
from reconciler.models import TextDoc  # noqa: E402


def write(root: Path, name: str, text: str) -> None:
    (root / name).write_text(text, encoding="utf-8")


class Formats(unittest.TestCase):
    def test_csvs_are_recognised_by_their_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "executor_ledger.csv", "date,type,category,payee_or_source,description,amount\n"
                  "2024-01-05,Disbursement,Funeral,Elmwood Chapel,Funeral services (Chq #1),900.00\n")
            write(root, "statement_export.csv", "date,reference,description,credit,debit,balance\n"
                  "2024-01-01,OPEN,OPENING BALANCE,,,1000.00\n2024-01-06,CHQ-1,ELMWOOD CHAPEL,,900.00,100.00\n")
            m = load_matter(tmp)
            self.assertEqual(len(m.accounts), 1)
            self.assertIn("Elmwood Chapel", m.accounts[0].description)
            self.assertEqual(len(m.bank), 1)            # the opening-balance line moves no money
            self.assertEqual(m.bank_closing, Decimal("100.00"))

    def test_summary_labels_anywhere_on_the_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "executor_accounts_summary.txt",
                  "Add: Total Receipts (Capital and Revenue):   $1,000.00\n"
                  "Less: Total Disbursements and Distributions:   $900.00\n"
                  "Stated Closing Cash Balance (May 1, 2025):   $100.00\n")
            m = load_matter(tmp)
            self.assertEqual(m.summary["total_disbursements"][0], Decimal("900.00"))
            self.assertEqual(m.summary["balance_on_hand"][0], Decimal("100.00"))

    def test_long_dates_and_document_dates(self):
        self.assertEqual(find_date("Date Signed:  September 18, 2025"), date(2025, 9, 18))
        self.assertEqual(find_date("paid on 15 January 2024."), date(2024, 1, 15))
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "notice.txt", "Date Reprinted: August 14, 2025\nNOTICE OF ASSESSMENT\n"
                  "Date of Notice:     January 17, 2025\nDate Return Filed: November 28, 2024\n")
            d = load_matter(tmp).texts[0]
            self.assertEqual((d.date, d.reprinted), (date(2025, 1, 17), date(2025, 8, 14)))

    def test_wrapped_sentences_are_joined_and_abbreviations_do_not_end_them(self):
        doc = TextDoc("letter.txt", ["Dear Sir,", "", "The report from Northland Appraisals Ltd. has not yet been",
                                     "received by our office.", "", "Yours truly,"])
        s = [x for x in statements(doc) if "received" in x.text][0]
        self.assertIn("Appraisals Ltd. has not yet been received", s.text)
        self.assertEqual(s.cite().locator, "lines 3-4")

    def test_form_title_after_issuer_line(self):
        self.assertEqual(classify_doc("form.txt", ["CANADA REVENUE AGENCY", "FORM TX19 - ASKING FOR A CLEARANCE CERTIFICATE"]),
                         "clearance_application")

    def test_hours_at_rate_invoice_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "invoice_legal_1.txt",
                  "STATEMENT OF ACCOUNT - INVOICE NO. 1\nDate: May 15, 2025\n"
                  "2025-04-04 | R. Lee |  1.8 hrs @ $550.00 | $   990.00 | Call with the executor\n"
                  "Total Professional Legal Fees:   $ 990.00\nHST at 13%:   $ 128.70\n"
                  "TOTAL INVOICE PAYABLE (HST-Inclusive):   $ 1,118.70\n")
            inv = invoices(load_matter(tmp))[0]
            self.assertEqual(len(inv.entries), 1)
            self.assertEqual((inv.entries[0].timekeeper, inv.entries[0].hours), ("R. Lee", Decimal("1.8")))
            self.assertEqual((inv.get("fees"), inv.get("total")), (Decimal("990.00"), Decimal("1118.70")))


    def test_newest_first_bank_export_with_one_signed_amount_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root, "cu_export.csv", "Posted Date,Value Date,Txn Code,Counterparty / Narrative,Signed Amount (CAD),Ledger Balance\n"
                  "17-Oct-2024,17-Oct-2024,ETR DR,ELMWOOD CHAPEL,-900.00,1100.00\n"
                  "30-Sep-2024,30-Sep-2024,INT CR,QUARTERLY INTEREST,+1000.00,2000.00\n"
                  "02-Sep-2024,02-Sep-2024,OPENING,OPENING TRANSFER,,1000.00\n")
            m = load_matter(tmp)
            self.assertEqual([(t.direction, t.amount) for t in m.bank], [("in", Decimal("1000.00")), ("out", Decimal("900.00"))])
            self.assertEqual(m.bank[0].date, date(2024, 9, 30))
            self.assertEqual((m.bank_closing, m.bank_closing_line), (Decimal("1100.00"), "line 2"))

    def test_ledger_with_inflow_outflow_columns_and_month_first_dates(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "estate_ledger.csv", "ItemNo,EntryDate,Schedule,Category,Party,Particulars,Inflow,Outflow\n"
                  'E-001,10/05/2023,Capital,Funeral,Elmwood Chapel,Service (Chq #1),,"$1,900.00"\n'
                  "E-002,10/24/2023,Revenue,Refund,Elm Telecom,Final credit,$15.90,\n")
            m = load_matter(tmp)
            self.assertEqual([(t.id, t.date, t.direction, t.amount) for t in m.accounts],
                             [("E-001", date(2023, 10, 5), "out", Decimal("1900.00")),
                              ("E-002", date(2023, 10, 24), "in", Decimal("15.90"))])
            self.assertIn("Elmwood Chapel", m.accounts[0].description)

    def test_scan_framing_is_not_the_title_and_dates_can_share_a_line(self):
        lines = ["[SCAN-OCR 300DPI | PAGE 1 OF 1]", "=" * 40, "CANADA REVENUE AGENCY",
                 "NOTICE OF ASSESSMENT -- T3 TRUST INCOME TAX RETURN (2024)", "=" * 40]
        self.assertEqual(classify_doc("scan_cra_noa_t3_2024.txt", lines), "notice_of_assessment")
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "scan_invoice.txt", "[SCAN-OCR 300DPI]\nELM & OAK LLP\n"
                  "STATEMENT OF ACCOUNT:  EO-1             DATE: March 14, 2025\n"
                  "PERIOD: Oct 1, 2024 - Mar 12, 2025\n")
            self.assertEqual(load_matter(tmp).texts[0].date, date(2025, 3, 14))

    def test_space_aligned_invoice_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(Path(tmp), "scan_invoice_legal_1.txt", "ELM & OAK LLP\nSTATEMENT OF ACCOUNT: EO-1   DATE: May 1, 2025\n"
                  "2025-04-04  R. Lee    1.8h @ $550.00  $  990.00  Call with the executor\n"
                  "2025-04-05  R. Lee    1.0h @ $550.00  $  550.00  Review the will\n"
                  "  Total Professional Legal Fees ......  $ 1,540.00\n"
                  "  SUBTOTAL (PRE-HST) .................  $ 1,600.00\n"
                  "  Nova Scotia HST (15%) ..............  $   240.00\n"
                  "  TOTAL ACCOUNT PAYABLE (HST-INCLUSIVE)  $ 1,840.00\n")
            inv = invoices(load_matter(tmp))[0]
            self.assertEqual(len(inv.entries), 2)
            self.assertEqual({k: v for k, (v, _) in inv.stated.items()},
                             {"fees": Decimal("1540.00"), "subtotal": Decimal("1600.00"),
                              "tax": Decimal("240.00"), "total": Decimal("1840.00")})

    def test_executor_commission_counts_as_compensation_but_a_brokerage_commission_does_not(self):
        from reconciler.rules._common import is_compensation
        self.assertTrue(is_compensation("Executor commission calculated and drawn (Chq #314)"))
        self.assertTrue(is_compensation("Estate trustee compensation"))
        self.assertFalse(is_compensation("Brokerage commission on sale of the house"))

    def test_legacy_listed_without_the_words_the_sum_of(self):
        from reconciler.rules.bequests import GIFT
        hit = GIFT.search("(c) EIGHTEEN THOUSAND DOLLARS ($18,000.00) to the ELMTOWN NATURALISTS SOCIETY (Elmtown) to fund prizes.")
        self.assertEqual((hit.group(1), hit.group(2)), ("18,000.00", "ELMTOWN NATURALISTS SOCIETY"))


class Precision(unittest.TestCase):
    """Fixes for false alarms seen on held-out matters. Invented data."""

    def matter(self, files: dict) -> object:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        for name, text in files.items():
            write(root, name, text)
        return load_matter(self.tmp.name)

    def tearDown(self):
        if hasattr(self, "tmp"):
            self.tmp.cleanup()

    LEDGER = ("date,type,category,payee_or_source,description,amount\n"
              "2025-02-20,Disbursement,Distributions,Ann Roe,Interim residuary distribution (Chq #8),50000.00\n"
              "2025-02-20,Disbursement,Distributions,Ben Roe,Interim residuary distribution (Chq #9),50000.00\n"
              "2024-12-06,Receipt,Real Estate,Lake & Co (In Trust),Net closing sale proceeds - 12 Elm St,500000.00\n")
    BANK = ("date,reference,description,credit,debit,balance\n"
            "2024-12-06,W1,LAKE & CO TRUST - 12 ELM NET PROCEEDS,500000.00,,500000.00\n"
            "2025-02-20,C8,ANN ROE - DISTRIBUTION,,50000.00,450000.00\n"
            "2025-02-20,C9,BEN ROE - DISTRIBUTION,,50000.00,400000.00\n")

    def findings(self, letter: str) -> list:
        from reconciler.checks import run_all
        m = self.matter({"accounts_x.csv": self.LEDGER, "bank_x.csv": self.BANK, "letter.txt": letter})
        return [f for f in run_all(m) if f.type == "letter_vs_records"]

    def test_combined_same_day_payments_are_not_a_mismatch(self):
        self.assertEqual(self.findings("Dear Ann,\nFollowing your combined $100,000.00 interim residuary "
                                       "distribution, the rest is held.\n"), [])

    def test_gross_price_is_not_compared_with_net_proceeds(self):
        got = self.findings("Dear Ann,\nThe sale of 12 Elm St closed for a gross price of $540,000.00, with "
                            "net closing proceeds of $490,000.00 paid to the estate.\n")
        self.assertEqual([f.amount for f in got], [Decimal("10000.00")])     # only the net figure

    def test_a_figure_far_from_any_entry_is_not_called_the_same_item(self):
        self.assertEqual(self.findings("Dear Ann,\nThe 12 Elm St sale proceeds will be invested in a "
                                       "$5,000.00 closing fund.\n"), [])

    def test_letters_are_never_classified_as_what_they_enclose(self):
        self.assertIsNone(classify_doc("letter_cpa_t3_filing.txt", ["ACME CPA", "Date: May 8, 2025", "Dear G,"]))

    def test_personal_representative_is_not_personal_advice(self):
        from reconciler.rules.personal_fees import PERSONAL
        self.assertIsNone(PERSONAL.search("Prepare transmission to surviving personal representative"))
        self.assertIsNotNone(PERSONAL.search("Conference with the executor personally"))

    def test_a_cheque_that_cleared_late_is_a_date_difference_not_an_amount_difference(self):
        from reconciler.checks import run_all
        m = self.matter({
            "accounts_x.csv": "date,type,description,amount\n"
                              "2024-06-24,Disbursement,City of Elmtown property tax (Chq #4),2890.00\n"
                              "2024-06-21,Disbursement,Elmtown Property Appraisals - final,1700.00\n",
            "bank_x.csv": "date,description,credit,debit,balance\n"
                          "2024-06-21,ELMTOWN PROPERTY APPRAISALS,,1700.00,1000.00\n"
                          "2024-07-02,CITY OF ELMTOWN - TAX,,2890.00,0.00\n"})
        self.assertEqual({f.type for f in run_all(m)}, {"date_mismatch"})


if __name__ == "__main__":
    unittest.main()
