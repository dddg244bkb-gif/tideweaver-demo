#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic reconciliation QA tests. Standard library unittest; openpyxl only for the workbook test."""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from recon_qa import InputError, money_str, run_recon  # noqa: E402

CLEAN = ROOT / "sample_data" / "clean"
DEMO = ROOT / "sample_data" / "demo"
OUTPUT_FILES = ("summary.json", "summary.csv", "payout_reconciliation.csv", "bank_matches.csv",
                "exceptions.csv", "order_components.csv", "recon_qa_demo.xlsx")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def edit_row(path: Path, key: str, value: str, **updates: str) -> None:
    rows = read_csv(path)
    found = 0
    for row in rows:
        if row[key] == value:
            row.update(updates)
            found += 1
    if found != 1:
        raise AssertionError(f"expected exactly one {key}={value} in {path}, got {found}")
    write_csv(path, rows)


class ReconTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="recon_qa_test_")
        self.tmp = Path(self._tmp.name)
        self.input_dir = self.tmp / "input"
        self.output_dir = self.tmp / "output"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def fresh_clean(self) -> Path:
        """Reset the writable test sandbox to a pristine copy of the clean fixture."""
        for path in (self.input_dir, self.output_dir):
            if path.exists():
                shutil.rmtree(path)
        shutil.copytree(CLEAN, self.input_dir)
        return self.input_dir

    def run_input(self, source: Path | None = None, **kwargs) -> dict:
        return run_recon(source or self.input_dir, self.output_dir, **kwargs)

    def codes(self, result: dict) -> list[tuple[str, str, str]]:
        return [(r["layer"], r["code"], r["record_id"]) for r in result["exception_rows"]]


class SampleScenarioTests(ReconTestCase):
    def test_01_clean_is_fully_reconciled(self) -> None:
        result = self.run_input(CLEAN)
        s = result["summary"]
        self.assertTrue(s["fully_reconciled"])
        c = s["counts"]
        self.assertEqual((c["orders_raw_rows"], c["orders_valid_unique"]), (8, 8))
        self.assertEqual((c["order_events_raw_rows"], c["order_events_valid"]), (20, 20))
        self.assertEqual((c["payout_ids_total"], c["payouts_exact"], c["payouts_order_manual_review"]), (4, 4, 0))
        self.assertEqual((c["payouts_with_declared_rounding"], c["rounding_applied_count"]), (0, 0))
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_unmatched"], c["payouts_bank_manual_review"]), (4, 0, 0))
        self.assertEqual((c["bank_deposits_raw_rows"], c["bank_matched"], c["bank_unmatched"], c["bank_manual_review"]), (4, 4, 0, 0))
        self.assertEqual(c["exceptions_total"], 0)
        self.assertEqual(result["exception_rows"], [])
        self.assertEqual(s["amounts_by_currency"], {"USD": {"valid_events_net": "677.21", "payouts_total": "677.21", "bank_deposits_total": "677.21"}})
        self.assertEqual(s["data_origin"], "synthetic-fictional-demo-only")
        self.assertEqual(set(s["input_sha256"]), {"orders.csv", "order_events.csv", "payouts.csv", "bank_deposits.csv", "config.json"})
        self.assertTrue(all(r["order_status"] == "MATCHED_EXACT" and r["bank_status"] == "MATCHED" for r in result["payout_rows"]))
        self.assertTrue(all(r["status"] == "MATCHED" for r in result["bank_rows"]))
        lags = {r["payout_id"]: r["bank_lag_days"] for r in result["payout_rows"]}
        self.assertEqual(lags, {"P-2001": "0", "P-2002": "1", "P-2003": "1", "P-2004": "3"})
        # The corrected first sample entry: 245.00 sales - 8.01 fees = 236.99, not 228.99.
        p2001 = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p2001["order_net"], p2001["payout_amount"], p2001["bank_amount"], p2001["order_difference"]), ("236.99", "236.99", "236.99", "0.00"))
        # Refunds, chargebacks and reserve timing are visible as signed components, not hidden adjustments.
        components = {(r["payout_id"], r["order_id"], r["event_type"]): r for r in result["component_rows"]}
        self.assertEqual(components[("P-2002", "O-1005", "refund")]["amount"], "-25.00")
        self.assertEqual(components[("P-2002", "O-1004", "chargeback")]["amount"], "-150.00")
        self.assertEqual(components[("P-2003", "O-1006", "reserve_hold")]["amount"], "-40.00")
        self.assertEqual(components[("P-2004", "O-1006", "reserve_release")]["amount"], "40.00")

    def test_02_demo_expected_exceptions_and_no_guessing(self) -> None:
        result = self.run_input(DEMO)
        s = result["summary"]
        self.assertFalse(s["fully_reconciled"])
        c = s["counts"]
        self.assertEqual((c["orders_raw_rows"], c["order_events_raw_rows"], c["order_events_valid"]), (15, 34, 31))
        self.assertEqual((c["payouts_raw_rows"], c["payout_ids_total"]), (11, 11))
        self.assertEqual((c["payouts_exact"], c["payouts_with_declared_rounding"], c["payouts_order_manual_review"]), (6, 1, 4))
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_unmatched"], c["payouts_bank_manual_review"]), (9, 1, 1))
        self.assertEqual((c["bank_deposits_raw_rows"], c["bank_matched"], c["bank_unmatched"], c["bank_manual_review"]), (12, 9, 2, 1))
        self.assertEqual(c["exceptions_total"], 9)
        self.assertEqual(s["amounts_by_currency"], {"USD": {"valid_events_net": "957.395", "payouts_total": "986.41", "bank_deposits_total": "1051.72"}})
        self.assertEqual(self.codes(result), [
            ("orders", "DUPLICATE_EVENT_ID", "EV-3701"),
            ("orders", "EVENT_UNKNOWN_PAYOUT", "EV-3901"),
            ("payout", "UNEXPLAINED_SMALL_DIFFERENCE", "P-3002"),
            ("payout", "AMOUNT_MISMATCH", "P-3003"),
            ("payout", "PAYOUT_MISSING_ORDER_EVIDENCE", "P-3006"),
            ("bank", "PAYOUT_BANK_UNMATCHED", "P-3005"),
            ("bank", "BANK_AMOUNT_MISMATCH", "TXN-D004"),
            ("bank", "BANK_MISSING_REFERENCE", "TXN-D007"),
            ("bank", "BANK_MISSING_REFERENCE", "TXN-D008"),
        ])
        by_id = {r["payout_id"]: r for r in result["payout_rows"]}
        p = by_id["P-3001"]
        self.assertEqual((p["order_net"], p["order_difference"], p["order_rounding_adjustment"], p["order_status"]), ("32.835", "0.005", "0.005", "MATCHED_WITH_ROUNDING"))
        self.assertEqual(p["bank_status"], "MATCHED")  # The 0.005 difference remains visible, not rounded away.
        p = by_id["P-3002"]
        self.assertEqual((p["order_net"], p["payout_amount"], p["order_difference"], p["order_status"]), ("38.80", "38.81", "0.01", "MANUAL_REVIEW"))
        self.assertEqual((p["bank_txn_id"], p["bank_status"]), ("TXN-D002", "MATCHED"))
        p = by_id["P-3003"]
        self.assertEqual((p["order_net"], p["payout_amount"], p["order_difference"], p["order_status"]), ("62.00", "60.00", "-2.00", "MANUAL_REVIEW"))
        self.assertEqual((p["bank_txn_id"], p["bank_status"]), ("TXN-D003", "MATCHED"))
        p = by_id["P-3004"]
        self.assertEqual((p["order_net"], p["order_status"], p["order_difference"]), ("96.90", "MATCHED_EXACT", "0.00"))
        self.assertEqual((p["bank_txn_id"], p["bank_amount"], p["bank_difference"], p["bank_status"]), ("TXN-D004", "96.00", "-0.90", "MANUAL_REVIEW"))
        p = by_id["P-3005"]
        self.assertEqual((p["order_status"], p["bank_status"], p["bank_txn_id"], p["bank_amount"]), ("MATCHED_EXACT", "UNMATCHED", "", ""))
        p = by_id["P-3006"]
        self.assertEqual((p["order_net"], p["order_difference"], p["order_status"]), ("", "", "MANUAL_REVIEW"))  # Missing evidence is not zero.
        self.assertEqual((p["bank_txn_id"], p["bank_status"]), ("TXN-D005", "MATCHED"))
        p = by_id["P-3007"]
        self.assertEqual((p["order_net"], p["order_difference"], p["order_status"]), ("", "", "MANUAL_REVIEW"))
        self.assertEqual(p["event_ids"], "EV-3702")  # Both copies of EV-3701 are quarantined; EV-3702 is shown but excluded.
        self.assertEqual((p["bank_txn_id"], p["bank_status"]), ("TXN-D006", "MATCHED"))
        dup = result["exception_rows"][0]
        self.assertEqual((dup["record_id"], dup["row_refs"]), ("EV-3701", "32,33"))
        amt = next(r for r in result["exception_rows"] if r["record_id"] == "TXN-D004")
        self.assertEqual((amt["expected_amount"], amt["actual_amount"], amt["difference"]), ("96.90", "96.00", "-0.90"))
        small = next(r for r in result["exception_rows"] if r["record_id"] == "P-3002")
        self.assertEqual((small["expected_amount"], small["actual_amount"], small["difference"]), ("38.80", "38.81", "0.01"))
        missing = next(r for r in result["exception_rows"] if r["record_id"] == "P-3006")
        self.assertEqual((missing["expected_amount"], missing["actual_amount"], missing["difference"]), ("", "10.00", ""))
        comps = {(r["payout_id"], r["order_id"], r["event_type"]): r for r in result["component_rows"]}
        self.assertEqual([k for k in comps if k[0] == "P-3007"], [("P-3007", "O-3008", "fee")])
        self.assertEqual((comps[("P-3007", "O-3008", "fee")]["amount"], comps[("P-3007", "O-3008", "fee")]["component_status"]), ("-0.65", "partial_excluded_from_match"))
        self.assertFalse(any(k[0] == "P-3006" for k in comps))
        # Equal amount is never enough for a bank match.
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-D002"]["status"], bank["TXN-D002"]["referenced_payout_id"]), ("MATCHED", "P-3002"))
        self.assertEqual((bank["TXN-D007"]["status"], bank["TXN-D007"]["referenced_payout_id"], bank["TXN-D007"]["bank_amount"]), ("UNMATCHED", "", "38.81"))
        self.assertEqual((bank["TXN-D008"]["status"], bank["TXN-D008"]["referenced_payout_id"]), ("UNMATCHED", ""))
        self.assertNotIn("TXN-D007", [r["bank_txn_id"] for r in result["payout_rows"]])

    def test_03_rounding_only_with_matching_declaration_and_tolerance(self) -> None:
        self.fresh_clean()
        edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2001", amount="237.00", rounding_adjustment="0.01")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", amount="237.00")
        result = self.run_input()
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_net"], p["payout_amount"], p["order_difference"], p["order_rounding_adjustment"]), ("236.99", "237.00", "0.01", "0.01"))
        self.assertEqual((p["order_status"], p["bank_status"]), ("MATCHED_WITH_ROUNDING", "MATCHED"))
        self.assertEqual(result["exception_rows"], [])
        self.assertFalse(result["summary"]["fully_reconciled"])  # Strict definition admits only MATCHED_EXACT + MATCHED.
        # Override below declared adjustment: no silent absorption.
        raw = self.run_input(tolerance="0.005")
        self.assertEqual(self.codes(raw), [("payout", "ROUNDING_EXCEEDS_TOLERANCE", "P-2001")])
        p = next(r for r in raw["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_status"], p["order_difference"]), ("MANUAL_REVIEW", "0.01"))
        self.assertEqual(p["bank_status"], "MATCHED")
        self.assertEqual(raw["summary"]["rules"]["rounding_tolerance"], "0.005")
        # Undeclared small difference stays manual even when well inside tolerance.
        edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2001", rounding_adjustment="0.00")
        small = self.run_input()
        self.assertEqual(self.codes(small), [("payout", "UNEXPLAINED_SMALL_DIFFERENCE", "P-2001")])
        wider = self.run_input(tolerance="0.02")
        self.assertEqual(self.codes(wider), [("payout", "UNEXPLAINED_SMALL_DIFFERENCE", "P-2001")])
        # Declared adjustment contradicting a zero difference is not accepted.
        edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2001", amount="236.99", rounding_adjustment="0.01")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", amount="236.99")
        inconsistent = self.run_input()
        self.assertEqual(self.codes(inconsistent), [("payout", "ROUNDING_DECLARATION_INCONSISTENT", "P-2001")])
        p = next(r for r in inconsistent["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_net"], p["order_difference"], p["order_rounding_adjustment"], p["order_status"]), ("236.99", "0.00", "0.01", "MANUAL_REVIEW"))

    def test_04_missing_and_ambiguous_bank_references_are_not_guessed(self) -> None:
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference="")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C002", bank_reference="PAYOUT P-2002 P-2003")
        result = self.run_input()
        self.assertEqual(self.codes(result), [
            ("bank", "PAYOUT_BANK_UNMATCHED", "P-2001"),
            ("bank", "BANK_MISSING_REFERENCE", "TXN-C001"),
            ("bank", "BANK_AMBIGUOUS_REFERENCE", "TXN-C002"),
            ("bank", "BANK_PAYOUT_EVIDENCE_BLOCKED", "TXN-C003"),
        ])
        # P-2002/P-2003 are blocked by ambiguity, not reported as plain unmatched.
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-C001"]["status"], bank["TXN-C001"]["referenced_payout_id"]), ("UNMATCHED", ""))
        self.assertEqual((bank["TXN-C002"]["status"], bank["TXN-C002"]["referenced_payout_id"]), ("MANUAL_REVIEW", "P-2002|P-2003"))
        self.assertEqual((bank["TXN-C003"]["status"], bank["TXN-C003"]["detail"].startswith("payout P-2003 另有重复/歧义银行证据")), ("MANUAL_REVIEW", True))
        self.assertEqual(bank["TXN-C004"]["status"], "MATCHED")
        by_id = {r["payout_id"]: r for r in result["payout_rows"]}
        self.assertEqual((by_id["P-2001"]["bank_status"], by_id["P-2001"]["bank_txn_id"]), ("UNMATCHED", ""))
        self.assertNotIn("TXN-C003", [by_id["P-2003"].get("bank_txn_id")])
        self.assertEqual(by_id["P-2003"]["bank_txn_id"], "")
        self.assertEqual((by_id["P-2002"]["bank_status"], by_id["P-2002"]["bank_txn_id"]), ("MANUAL_REVIEW", ""))
        self.assertFalse(result["summary"]["fully_reconciled"])
        # Case-sensitive exact token matching: lowercase payout id is not evidence.
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference="PAYOUT:p-2001")
        result = self.run_input()
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual(bank["TXN-C001"]["status"], "UNMATCHED")
        self.assertIn(("bank", "BANK_MISSING_REFERENCE", "TXN-C001"), self.codes(result))
        self.assertIn(("bank", "PAYOUT_BANK_UNMATCHED", "P-2001"), self.codes(result))

    def test_05_multiple_bank_references_and_duplicate_bank_rows(self) -> None:
        self.fresh_clean()
        rows = read_csv(self.input_dir / "bank_deposits.csv")
        rows.append({"bank_txn_id": "TXN-X001", "value_date": "2026-01-07", "amount": "236.99", "currency": "USD", "bank_reference": "Second credit for P-2001"})
        write_csv(self.input_dir / "bank_deposits.csv", rows)
        result = self.run_input()
        self.assertEqual(self.codes(result), [("bank", "BANK_MULTIPLE_REFERENCES", "TXN-C001"), ("bank", "BANK_MULTIPLE_REFERENCES", "TXN-X001")])
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-C001"]["status"], bank["TXN-X001"]["status"]), ("MANUAL_REVIEW", "MANUAL_REVIEW"))
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["bank_status"], p["bank_txn_id"], p["order_status"]), ("MANUAL_REVIEW", "", "MATCHED_EXACT"))
        c = result["summary"]["counts"]
        self.assertEqual((c["bank_deposits_raw_rows"], c["bank_matched"], c["bank_manual_review"]), (5, 3, 2))
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_manual_review"]), (3, 1))
        # Duplicate bank transaction id: BOTH copies quarantined; no dedupe-and-match.
        self.fresh_clean()
        rows = read_csv(self.input_dir / "bank_deposits.csv")
        rows.append(dict(rows[0]))
        write_csv(self.input_dir / "bank_deposits.csv", rows)
        result = self.run_input()
        self.assertEqual(self.codes(result), [("bank", "DUPLICATE_BANK_TXN_ID", "TXN-C001")])
        self.assertEqual(len(result["bank_rows"]), 4)
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual(bank["TXN-C001"]["status"], "MANUAL_REVIEW")
        self.assertEqual(bank["TXN-C001"]["bank_amount"], "")
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["bank_status"], p["bank_txn_id"]), ("MANUAL_REVIEW", ""))
        c = result["summary"]["counts"]
        self.assertEqual((c["bank_deposits_raw_rows"], c["bank_ids_total"], c["bank_matched"], c["bank_manual_review"]), (5, 4, 3, 1))
        self.assertEqual(result["exception_rows"][0]["row_refs"], "2,6")  # both physical CSV lines incl. header offset; neither copy is used

    def test_06_duplicate_payout_and_invalid_event_block_only_affected_layer(self) -> None:
        self.fresh_clean()
        rows = read_csv(self.input_dir / "payouts.csv")
        rows.append(dict(rows[-1]))  # duplicate P-2004
        write_csv(self.input_dir / "payouts.csv", rows)
        result = self.run_input()
        self.assertEqual(self.codes(result), [
            ("orders", "EVENT_UNKNOWN_PAYOUT", "EV-1018"),
            ("orders", "EVENT_UNKNOWN_PAYOUT", "EV-1019"),
            ("orders", "EVENT_UNKNOWN_PAYOUT", "EV-1020"),
            ("payout", "DUPLICATE_PAYOUT_ID", "P-2004"),
            ("bank", "BANK_PAYOUT_EVIDENCE_INVALID", "TXN-C004"),
        ])
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2004")
        self.assertEqual((p["payout_amount"], p["order_net"], p["order_status"], p["bank_status"], p["bank_txn_id"]), ("", "", "MANUAL_REVIEW", "MANUAL_REVIEW", ""))
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-C004"]["status"], bank["TXN-C004"]["payout_amount"]), ("MANUAL_REVIEW", ""))
        self.assertIn("P-2004", bank["TXN-C004"]["detail"])
        c = result["summary"]["counts"]
        self.assertEqual((c["payouts_raw_rows"], c["payout_ids_total"], c["payouts_exact"]), (5, 4, 3))
        self.assertEqual((c["order_events_raw_rows"], c["order_events_valid"]), (20, 17))
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_manual_review"]), (3, 1))
        self.assertEqual(result["summary"]["amounts_by_currency"]["USD"], {"valid_events_net": "564.69", "payouts_total": "564.69", "bank_deposits_total": "677.21"})
        # Invalid signed event (sale written negative) blocks P-2001 order layer but leaves matching bank evidence visible.
        self.fresh_clean()
        edit_row(self.input_dir / "order_events.csv", "event_id", "EV-1001", amount="-120.00")
        result = self.run_input()
        self.assertEqual(self.codes(result), [("orders", "INVALID_EVENT", "EV-1001")])
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_net"], p["order_difference"], p["order_status"]), ("", "", "MANUAL_REVIEW"))
        self.assertEqual((p["bank_status"], p["bank_txn_id"]), ("MATCHED", "TXN-C001"))
        self.assertEqual(p["event_ids"], "EV-1002;EV-1003;EV-1004;EV-1005;EV-1006")  # other valid events are shown but excluded from net
        comps = [r for r in result["component_rows"] if r["payout_id"] == "P-2001"]
        self.assertEqual([(r["event_type"], r["amount"], r["event_count"], r["component_status"]) for r in comps], [
            ("fee", "-3.78", "1", "partial_excluded_from_match"),
            ("sale", "80.00", "1", "partial_excluded_from_match"),
            ("fee", "-2.62", "1", "partial_excluded_from_match"),
            ("sale", "45.00", "1", "partial_excluded_from_match"),
            ("fee", "-1.61", "1", "partial_excluded_from_match"),
        ])
        c = result["summary"]["counts"]
        self.assertEqual((c["order_events_valid"], c["payouts_exact"], c["payouts_order_manual_review"], c["payouts_bank_matched"]), (19, 3, 1, 4))

    def test_07_bank_predate_currency_and_amount_checks(self) -> None:
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C004", value_date="2026-01-11")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C002", currency="CAD")
        result = self.run_input()
        self.assertEqual(self.codes(result), [("bank", "BANK_CURRENCY_MISMATCH", "TXN-C002"), ("bank", "BANK_PREDATES_PAYOUT", "TXN-C004")])
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-C002"]["status"], bank["TXN-C002"]["lag_days"], bank["TXN-C002"]["difference"]), ("MANUAL_REVIEW", "1", ""))
        self.assertEqual((bank["TXN-C004"]["status"], bank["TXN-C004"]["lag_days"], bank["TXN-C004"]["difference"]), ("MANUAL_REVIEW", "-1", "0.00"))
        by_id = {r["payout_id"]: r for r in result["payout_rows"]}
        self.assertEqual((by_id["P-2002"]["bank_status"], by_id["P-2004"]["bank_status"]), ("MANUAL_REVIEW", "MANUAL_REVIEW"))
        self.assertEqual((by_id["P-2002"]["order_status"], by_id["P-2004"]["order_status"]), ("MATCHED_EXACT", "MATCHED_EXACT"))
        # Different currency is totalled separately, never added to USD and never converted.
        self.assertEqual(result["summary"]["amounts_by_currency"]["CAD"], {"valid_events_net": "0.00", "payouts_total": "0.00", "bank_deposits_total": "57.56"})
        # Bank over/short against payout is manual; there is no bank-side rounding tolerance.
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", amount="237.00")
        result = self.run_input(tolerance="0.02")
        self.assertEqual(self.codes(result), [("bank", "BANK_AMOUNT_MISMATCH", "TXN-C001")])
        ex = result["exception_rows"][0]
        self.assertEqual((ex["expected_amount"], ex["actual_amount"], ex["difference"]), ("236.99", "237.00", "0.01"))
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_status"], p["bank_status"], p["bank_difference"]), ("MATCHED_EXACT", "MANUAL_REVIEW", "0.01"))


class OutputContractTests(ReconTestCase):
    def test_08_workbook_sheets_values_and_no_formulas(self) -> None:
        from openpyxl import load_workbook
        result = self.run_input(DEMO)
        path = self.output_dir / "recon_qa_demo.xlsx"
        self.assertTrue(path.is_file())
        self.assertEqual(sorted(p.name for p in self.output_dir.iterdir()), sorted(OUTPUT_FILES))
        wb = load_workbook(path, data_only=False)
        self.assertEqual(wb.sheetnames, ["Summary", "Payout_Recon", "Bank_Matches", "Exceptions", "Order_Components"])
        expected_rows = {"Summary": (4, None), "Payout_Recon": (4, 1 + 11), "Bank_Matches": (1, 1 + 12), "Exceptions": (1, 1 + 9), "Order_Components": (1, 1 + 31)}
        for sheet_name, (header_row, last_row) in expected_rows.items():
            ws = wb[sheet_name]
            self.assertFalse(ws.sheet_view.showGridLines)
            for row in ws.iter_rows():
                for cell in row:
                    self.assertNotEqual(cell.data_type, "f", f"unexpected formula in {sheet_name}!{cell.coordinate}")
            if last_row is not None:
                self.assertEqual(ws.max_row, last_row, sheet_name)
                self.assertEqual(ws.freeze_panes, "A2")
            else:
                self.assertEqual(ws.freeze_panes, None)
        # Title and CSV/JSON-canonical disclaimer are readable text, not a hidden data sheet.
        self.assertIn("Synthetic Recon QA", wb["Summary"]["A1"].value)
        self.assertIn("不构成会计", wb["Summary"]["A2"].value)
        # Clean sample P-2001 is displayed at the corrected amount.
        clean_out = self.tmp / "clean_out"
        run_recon(CLEAN, clean_out)
        wb_clean = load_workbook(clean_out / "recon_qa_demo.xlsx", data_only=False)
        ws = wb_clean["Payout_Recon"]
        headers = [c.value for c in ws[1]]
        row = {headers[i]: ws.cell(row=2, column=i + 1).value for i in range(len(headers))}
        self.assertEqual(row["payout_id"], "P-2001")
        self.assertAlmostEqual(row["payout_amount"], 236.99, places=2)
        self.assertAlmostEqual(row["order_net"], 236.99, places=2)
        self.assertEqual(row["order_status"], "MATCHED_EXACT")
        self.assertEqual(wb_clean["Exceptions"].max_row, 1)
        # Sub-cent order values remain visible in the demo workbook snapshot, while CSV is canonical.
        ws = wb["Payout_Recon"]
        headers = [c.value for c in ws[1]]
        rows = [{headers[i]: ws.cell(row=r, column=i + 1).value for i in range(len(headers))} for r in range(2, ws.max_row + 1)]
        p = next(r for r in rows if r["payout_id"] == "P-3001")
        self.assertEqual(p["order_status"], "MATCHED_WITH_ROUNDING")
        self.assertAlmostEqual(p["payout_amount"], 32.84, places=2)
        self.assertAlmostEqual(p["order_net"], 32.835, places=4)
        self.assertAlmostEqual(p["order_difference"], 0.005, places=4)
        self.assertAlmostEqual(p["order_rounding_adjustment"], 0.005, places=4)
        self.assertIn("#,##0.0000", ws.cell(row=2, column=headers.index("order_net") + 1).number_format)
        ws_exc = wb["Exceptions"]
        ex_headers = [c.value for c in ws_exc[1]]
        ex_rows = [{ex_headers[i]: ws_exc.cell(row=r, column=i + 1).value for i in range(len(ex_headers))} for r in range(2, ws_exc.max_row + 1)]
        codes_xlsx = [(r["layer"], r["code"], r["record_id"]) for r in ex_rows]
        self.assertEqual(codes_xlsx, self.codes(result))
        self.assertEqual(ws_exc.auto_filter.ref, "A1:M10")

    def test_09_outputs_are_byte_deterministic(self) -> None:
        first = self.tmp / "first"
        second = self.tmp / "second"
        r1 = run_recon(DEMO, first)
        r2 = run_recon(DEMO, second)
        self.assertEqual(r1, r2)
        self.assertEqual(sorted(p.name for p in first.iterdir()), sorted(OUTPUT_FILES))
        for name in OUTPUT_FILES:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), f"{name} differs between identical runs")
        # Re-running into an existing directory overwrites the same fixed set, no stale extras.
        run_recon(DEMO, first)
        self.assertEqual(sorted(p.name for p in first.iterdir()), sorted(OUTPUT_FILES))
        summary = json.loads((first / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary, r1["summary"])
        # No wall-clock timestamps in canonical text outputs.
        for name in ("summary.json", "summary.csv", "exceptions.csv", "payout_reconciliation.csv"):
            text = (first / name).read_text(encoding="utf-8")
            self.assertNotIn("2026-12-", text)

    def test_10_cli_exit_codes_tolerance_and_optional_xlsx(self) -> None:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = [sys.executable, str(ROOT / "recon_qa.py"), str(CLEAN), str(self.output_dir), "--no-xlsx"]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT), timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("fully_reconciled=true", proc.stdout)
        self.assertIn("exceptions=0", proc.stdout)
        self.assertIn("valid_events_net=677.21 payouts_total=677.21 bank_deposits_total=677.21", proc.stdout)
        self.assertFalse((self.output_dir / "recon_qa_demo.xlsx").exists())
        self.assertEqual(sorted(p.name for p in self.output_dir.iterdir()), sorted(set(OUTPUT_FILES) - {"recon_qa_demo.xlsx"}))
        # Non-zero exit only for unusable inputs; reconciliation exceptions still exit 0.
        proc = subprocess.run([sys.executable, str(ROOT / "recon_qa.py"), str(DEMO), str(self.tmp / "demo_cli"), "--no-xlsx"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT), timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("fully_reconciled=false", proc.stdout)
        self.assertIn("exceptions=9", proc.stdout)
        proc = subprocess.run([sys.executable, str(ROOT / "recon_qa.py"), str(CLEAN), str(self.tmp / "bad"), "--tolerance", "-0.01"], capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT), timeout=120)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ERROR:", proc.stderr)
        with self.assertRaises(InputError):
            run_recon(CLEAN, self.tmp / "bad2", tolerance="-0.01")
        with self.assertRaises(InputError):
            run_recon(self.tmp / "does_not_exist", self.tmp / "bad3")
        with self.assertRaises(InputError):
            run_recon(CLEAN, self.tmp / "bad4", tolerance="abc")
        self.assertFalse((self.tmp / "bad" / "summary.json").exists())

    def test_11_money_string_is_exact_decimal(self) -> None:
        self.assertEqual(money_str(Decimal("32.8350")), "32.835")
        self.assertEqual(money_str(Decimal("-0.00")), "0.00")
        self.assertEqual(money_str(Decimal("0.10") + Decimal("0.20")), "0.30")
        self.assertNotEqual(money_str(Decimal("0.1") + Decimal("0.2")), "0.30000000000000004")


if __name__ == "__main__":
    unittest.main(verbosity=2)
