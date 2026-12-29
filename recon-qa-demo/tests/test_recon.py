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
import zipfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from recon_qa import (  # noqa: E402
    NUMERIC_CSV_COLUMNS,
    InputError,
    csv_safe_text,
    money_str,
    parse_decimal_value,
    parse_iso_date,
    read_csv_table,
    run_recon,
    valid_payout_id,
    write_workbook,
)

try:
    import openpyxl  # noqa: F401
    HAS_OPENPYXL = True
except ImportError:
    HAS_OPENPYXL = False
OPENPYXL_SKIP_REASON = "openpyxl 未安装（可选 xlsx 测试跳过）"
CLEAN = ROOT / "sample_data" / "clean"
DEMO = ROOT / "sample_data" / "demo"
OUTPUT_FILES = ("summary.json", "summary.csv", "payout_reconciliation.csv", "bank_matches.csv",
                "exceptions.csv", "order_components.csv", "recon_qa_demo.xlsx")
OUTPUT_FILES_NO_XLSX = tuple(name for name in OUTPUT_FILES if name != "recon_qa_demo.xlsx")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, strict=True))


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


def replace_payout_id_in_tables(input_dir: Path, old: str, new: str) -> None:
    """Replace payout_id references across payouts/events and bank_reference text (test helper)."""
    for name in ("payouts.csv", "order_events.csv"):
        path = input_dir / name
        rows = read_csv(path)
        for row in rows:
            if row.get("payout_id") == old:
                row["payout_id"] = new
        write_csv(path, rows)
    path = input_dir / "bank_deposits.csv"
    rows = read_csv(path)
    for row in rows:
        row["bank_reference"] = row["bank_reference"].replace(old, new)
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
        # Core scenario tests run without xlsx when openpyxl is unavailable (optional dependency).
        kwargs.setdefault("with_xlsx", HAS_OPENPYXL)
        return run_recon(source or self.input_dir, self.output_dir, **kwargs)

    def run_cli(self, source: Path, output: Path | str, *extra: str,
                python_flags: tuple[str, ...] = ()) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        cmd = [sys.executable, *python_flags, str(ROOT / "recon_qa.py"), str(source), str(output), *extra]
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(ROOT), timeout=120)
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
    @unittest.skipUnless(HAS_OPENPYXL, OPENPYXL_SKIP_REASON)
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
        third = self.tmp / "third"
        expected = sorted(OUTPUT_FILES if HAS_OPENPYXL else OUTPUT_FILES_NO_XLSX)
        r1 = run_recon(DEMO, first, with_xlsx=HAS_OPENPYXL)
        r2 = run_recon(DEMO, second, with_xlsx=HAS_OPENPYXL)
        self.assertEqual(r1, r2)
        self.assertEqual(sorted(p.name for p in first.iterdir()), expected)
        for name in expected:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), f"{name} differs between identical runs")
        # Re-running into an existing directory overwrites the same fixed set, no stale extras.
        run_recon(DEMO, first, with_xlsx=HAS_OPENPYXL)
        self.assertEqual(sorted(p.name for p in first.iterdir()), expected)
        summary = json.loads((first / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary, r1["summary"])
        # No wall-clock timestamps in canonical text outputs.
        for name in ("summary.json", "summary.csv", "exceptions.csv", "payout_reconciliation.csv"):
            text = (first / name).read_text(encoding="utf-8")
            self.assertNotIn("2026-12-", text)
        # --no-xlsx path is byte deterministic too and never creates a workbook.
        r3a = run_recon(DEMO, third, with_xlsx=False)
        third_copy = self.tmp / "third_copy"
        r3b = run_recon(DEMO, third_copy, with_xlsx=False)
        self.assertEqual(r3a, r3b)
        self.assertEqual(sorted(p.name for p in third.iterdir()), sorted(OUTPUT_FILES_NO_XLSX))
        for name in OUTPUT_FILES_NO_XLSX:
            self.assertEqual((third / name).read_bytes(), (third_copy / name).read_bytes(), f"{name} differs between no-xlsx runs")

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

    def test_17_stale_workbook_mode_switch_and_openpyxl_preflight(self) -> None:
        out = self.output_dir
        if HAS_OPENPYXL:
            r1 = run_recon(CLEAN, out, with_xlsx=True)
            self.assertEqual(r1["summary"]["counts"]["payouts_raw_rows"], 4)
            self.assertTrue((out / "recon_qa_demo.xlsx").is_file())
            from openpyxl import load_workbook
            self.assertEqual(load_workbook(out / "recon_qa_demo.xlsx")["Payout_Recon"].max_row, 5)
        else:
            out.mkdir(parents=True)
            (out / "recon_qa_demo.xlsx").write_bytes(b"stale workbook placeholder")
            self.assertTrue((out / "recon_qa_demo.xlsx").exists())
        # Mode switch to --no-xlsx in the same directory: stale workbook must disappear.
        proc = self.run_cli(DEMO, out, "--no-xlsx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse((out / "recon_qa_demo.xlsx").exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(OUTPUT_FILES_NO_XLSX))
        summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["counts"]["payouts_raw_rows"], summary["counts"]["exceptions_total"]), (11, 9))
        self.assertFalse(summary["fully_reconciled"])
        out_line = next(line for line in proc.stdout.splitlines() if line.startswith("outputs: "))
        self.assertEqual(out_line, "outputs: " + ", ".join(sorted(OUTPUT_FILES_NO_XLSX)))
        self.assertNotIn("recon_qa_demo.xlsx", out_line)
        # Unrelated user file is neither deleted nor reported as produced by this run.
        (out / "user_note.txt").write_text("keep me", encoding="utf-8")
        proc = self.run_cli(CLEAN, out, "--no-xlsx")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((out / "user_note.txt").exists())
        self.assertNotIn("user_note.txt", proc.stdout)
        out_line = next(line for line in proc.stdout.splitlines() if line.startswith("outputs: "))
        self.assertEqual(out_line, "outputs: " + ", ".join(sorted(OUTPUT_FILES_NO_XLSX)))
        # Standard-library-only run (python -B -S): --no-xlsx works, 6 files.
        sl_out = self.tmp / "stdlib_out"
        proc = self.run_cli(CLEAN, sl_out, "--no-xlsx", python_flags=("-B", "-S"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("fully_reconciled=true", proc.stdout)
        self.assertEqual(sorted(p.name for p in sl_out.iterdir()), sorted(OUTPUT_FILES_NO_XLSX))
        # xlsx requested without openpyxl: preflight fails before writing any file.
        missing_out = self.tmp / "missing_openpyxl_out"
        proc = self.run_cli(CLEAN, missing_out, python_flags=("-B", "-S"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ERROR:", proc.stderr)
        self.assertIn("openpyxl", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse(missing_out.exists())
        # Existing old output directory stays wholly untouched (no mixed new/old) on preflight failure.
        old_out = self.tmp / "old_out"
        old_out.mkdir()
        (old_out / "summary.json").write_text("OLD", encoding="utf-8")
        (old_out / "recon_qa_demo.xlsx").write_bytes(b"OLD")
        proc = self.run_cli(CLEAN, old_out, python_flags=("-B", "-S"))
        self.assertEqual(proc.returncode, 2)
        self.assertEqual((old_out / "summary.json").read_text(encoding="utf-8"), "OLD")
        self.assertEqual((old_out / "recon_qa_demo.xlsx").read_bytes(), b"OLD")

    def test_18_row_refs_are_physical_start_lines_with_multiline_fields(self) -> None:
        self.fresh_clean()
        path = self.input_dir / "order_events.csv"
        rows = read_csv(path)
        first = dict(rows[0])
        first["memo"] = "Synthetic order sale\ncontinued second physical line"
        dup = dict(first)
        dup["memo"] = "duplicate copy of EV-1001"
        rows[1]["amount"] = "3.78"  # EV-1002 fee written positive -> invalid signed event
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()), lineterminator="\n")
            writer.writeheader()
            writer.writerow(first)
            writer.writerow(dup)
            writer.writerows(rows[1:])
        physical = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(physical[0].split(",")[0], "event_id")
        self.assertTrue(physical[1].startswith("EV-1001"))
        self.assertIn("continued second physical line", physical[2])
        self.assertTrue(physical[3].startswith("EV-1001"))
        self.assertTrue(physical[4].startswith("EV-1002"))
        parsed = read_csv_table(path, ("event_id", "memo"))
        self.assertEqual([line for line, _row in parsed[:3]], [2, 4, 5])
        result = self.run_input()
        dup_ex = next(r for r in result["exception_rows"] if r["code"] == "DUPLICATE_EVENT_ID")
        self.assertEqual((dup_ex["record_id"], dup_ex["row_refs"]), ("EV-1001", "2,4"))
        bad_ex = next(r for r in result["exception_rows"] if r["code"] == "INVALID_EVENT" and r["record_id"] == "EV-1002")
        self.assertEqual(bad_ex["row_refs"], "5")
        self.assertTrue(physical[int(bad_ex["row_refs"]) - 1].startswith("EV-1002"))
        csv_ex = {(r["code"], r["record_id"]): r["row_refs"] for r in read_csv(self.output_dir / "exceptions.csv")}
        self.assertEqual(csv_ex[("DUPLICATE_EVENT_ID", "EV-1001")], "2,4")
        self.assertEqual(csv_ex[("INVALID_EVENT", "EV-1002")], "5")
        if HAS_OPENPYXL:
            from openpyxl import load_workbook
            ws = load_workbook(self.output_dir / "recon_qa_demo.xlsx")["Exceptions"]
            headers = [c.value for c in ws[1]]
            xrows = [{headers[i]: ws.cell(row=r, column=i + 1).value for i in range(len(headers))} for r in range(2, ws.max_row + 1)]
            xmap = {(r["code"], r["record_id"]): r["row_refs"] for r in xrows}
            self.assertEqual(xmap[("DUPLICATE_EVENT_ID", "EV-1001")], "2,4")
            self.assertEqual(xmap[("INVALID_EVENT", "EV-1002")], "5")

    def test_19_csv_neutralizes_formula_like_free_text_and_keeps_numeric_columns(self) -> None:
        dangerous_raw = ["=1+1", "+1", "-1", "@SUM", "\t=1+1", "\r+1", " \t=1+1", "\n@SUM", "  -1"]
        for raw in dangerous_raw:
            with self.subTest(raw=raw):
                self.assertEqual(csv_safe_text(raw), "'" + raw)
        for safe in ("P-2001", "236.99", "hello", "中文摘要", "0.00", ""):
            self.assertEqual(csv_safe_text(safe), safe)
        self.assertIsNone(csv_safe_text(None))
        input_values = ["=1+1", "+1", "-1", "@SUM", "\t=1+1", "\r=1+1", " \t=1+1"]
        for raw in input_values:
            with self.subTest(input=raw):
                self.fresh_clean()
                expected = raw.strip()
                edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2001", batch_id=raw)
                edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2002", batch_id=raw)
                edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference=raw + " PAYOUT P-2001")
                edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C002", bank_txn_id=raw, bank_reference=raw)
                result = self.run_input(with_xlsx=False)
                raw_p = {r["payout_id"]: r for r in result["payout_rows"]}
                self.assertEqual(raw_p["P-2001"]["batch_id"], expected)
                self.assertEqual(raw_p["P-2001"]["bank_status"], "MATCHED")
                self.assertEqual(raw_p["P-2002"]["bank_status"], "UNMATCHED")
                raw_b = {r["bank_txn_id"]: r for r in result["bank_rows"]}
                self.assertEqual(raw_b["TXN-C001"]["bank_reference"], expected + " PAYOUT P-2001")
                self.assertEqual(raw_b[expected]["bank_reference"], expected)
                raw_ex = result["exception_rows"]
                self.assertEqual(next(r for r in raw_ex if r["code"] == "PAYOUT_BANK_UNMATCHED" and r["record_id"] == "P-2002")["related_id"], expected)
                self.assertTrue(next(r for r in raw_ex if r["code"] == "BANK_MISSING_REFERENCE" and r["record_id"] == expected)["row_refs"].isdigit())
                out = self.output_dir
                pcsv = {r["payout_id"]: r for r in read_csv(out / "payout_reconciliation.csv")}
                self.assertEqual(pcsv["P-2001"]["batch_id"], "'" + expected)
                self.assertEqual(pcsv["P-2002"]["batch_id"], "'" + expected)
                self.assertEqual(pcsv["P-2001"]["payout_amount"], "236.99")
                self.assertEqual(pcsv["P-2001"]["order_net"], "236.99")
                bcsv = {r["bank_txn_id"]: r for r in read_csv(out / "bank_matches.csv")}
                self.assertEqual(bcsv["TXN-C001"]["bank_reference"], "'" + expected + " PAYOUT P-2001")
                self.assertEqual(bcsv["TXN-C001"]["bank_amount"], "236.99")
                self.assertEqual(bcsv["'" + expected]["bank_reference"], "'" + expected)
                self.assertEqual(bcsv["'" + expected]["bank_amount"], "57.56")
                self.assertEqual(bcsv["'" + expected]["status"], "UNMATCHED")
                ecsv = read_csv(out / "exceptions.csv")
                miss = next(r for r in ecsv if r["code"] == "BANK_MISSING_REFERENCE" and r["record_id"] == "'" + expected)
                self.assertEqual(miss["related_id"], "")
                unm = next(r for r in ecsv if r["code"] == "PAYOUT_BANK_UNMATCHED" and r["record_id"] == "P-2002")
                self.assertEqual(unm["related_id"], "'" + expected)
                self.assertEqual(unm["expected_amount"], "57.56")
                summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
                self.assertEqual(summary, result["summary"])
                # No non-numeric CSV cell in any export may begin with a formula-trigger character.
                for name in OUTPUT_FILES_NO_XLSX:
                    if not name.endswith(".csv"):
                        continue
                    for row in read_csv(out / name):
                        for col, val in row.items():
                            if col in NUMERIC_CSV_COLUMNS[name] or val == "":
                                continue
                            self.assertNotIn(val[0], "=+-@\t\r\n", f"{name}:{col}={val!r}")
                            self.assertNotIn(val.lstrip(" \t\r\n")[0] if val.lstrip(" \t\r\n") else "", "=+-@\t\r\n", f"{name}:{col}={val!r}")
        # Legitimate negative numeric formatting is untouched in all CSV exports.
        demo_out = self.tmp / "demo_numeric"
        run_recon(DEMO, demo_out, with_xlsx=False)
        comps = read_csv(demo_out / "order_components.csv")
        self.assertTrue(any(r["amount"] == "-3.78" for r in comps))
        self.assertFalse(any(r["amount"].startswith("'") for r in comps))
        pcsv = {r["payout_id"]: r for r in read_csv(demo_out / "payout_reconciliation.csv")}
        self.assertEqual((pcsv["P-3003"]["order_difference"], pcsv["P-3004"]["bank_difference"]), ("-2.00", "-0.90"))
        bcsv = {r["bank_txn_id"]: r for r in read_csv(demo_out / "bank_matches.csv")}
        self.assertEqual(bcsv["TXN-D004"]["difference"], "-0.90")
        ecsv = {r["record_id"]: r for r in read_csv(demo_out / "exceptions.csv")}
        self.assertEqual(ecsv["TXN-D004"]["difference"], "-0.90")
        self.assertEqual(ecsv["P-3003"]["difference"], "-2.00")
        scsv = {(r["section"], r["metric"]): r["value"] for r in read_csv(demo_out / "summary.csv")}
        self.assertEqual(scsv[("amounts", "USD.valid_events_net")], "957.395")
        self.assertEqual(scsv[("verdict", "fully_reconciled")], "false")

    @unittest.skipUnless(HAS_OPENPYXL, OPENPYXL_SKIP_REASON)
    def test_20_xlsx_forces_literal_strings_and_xml_has_no_formulas(self) -> None:
        from openpyxl import load_workbook
        for value in ("=1+1", "+1", "-1", "@SUM"):
            with self.subTest(value=value):
                self.fresh_clean()
                edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2001", batch_id=value)
                edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference=value)
                result = self.run_input()
                raw_p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
                raw_b = next(r for r in result["bank_rows"] if r["bank_txn_id"] == "TXN-C001")
                self.assertEqual(raw_p["batch_id"], value)
                self.assertEqual(raw_b["bank_reference"], value)
                xlsx = self.output_dir / "recon_qa_demo.xlsx"
                wb = load_workbook(xlsx, data_only=False)
                ws = wb["Payout_Recon"]
                headers = [c.value for c in ws[1]]
                prow = next(r for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=headers.index("payout_id") + 1).value == "P-2001")
                pcell = ws.cell(row=prow, column=headers.index("batch_id") + 1)
                self.assertEqual((pcell.data_type, pcell.value), ("s", value))
                ws = wb["Bank_Matches"]
                headers = [c.value for c in ws[1]]
                brow = next(r for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=headers.index("bank_txn_id") + 1).value == "TXN-C001")
                bcell = ws.cell(row=brow, column=headers.index("bank_reference") + 1)
                self.assertEqual((bcell.data_type, bcell.value), ("s", value))
                ws = wb["Exceptions"]
                headers = [c.value for c in ws[1]]
                exrow = next(r for r in range(2, ws.max_row + 1)
                             if ws.cell(row=r, column=headers.index("code") + 1).value == "PAYOUT_BANK_UNMATCHED"
                             and ws.cell(row=r, column=headers.index("record_id") + 1).value == "P-2001")
                ecell = ws.cell(row=exrow, column=headers.index("related_id") + 1)
                self.assertEqual((ecell.data_type, ecell.value), ("s", value))
                for sheet in wb.worksheets:
                    for row in sheet.iter_rows():
                        for cell in row:
                            self.assertNotEqual(cell.data_type, "f", f"{sheet.title}!{cell.coordinate}")
                with zipfile.ZipFile(xlsx) as zf:
                    self.assertTrue(any(n.startswith("xl/worksheets/") for n in zf.namelist()))
                    for name in zf.namelist():
                        if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                            xml = zf.read(name).decode("utf-8")
                            self.assertNotIn("<f>", xml)
                            self.assertNotIn("<f ", xml)
                            self.assertNotIn("<f/>", xml)
        # Leading tab/CR/whitespace values passed directly to the workbook writer stay exact literal text.
        self.fresh_clean()
        base = self.run_input(DEMO)
        payout_rows = [dict(r) for r in base["payout_rows"]]
        bank_rows = [dict(r) for r in base["bank_rows"]]
        exception_rows = [dict(r) for r in base["exception_rows"]]
        payout_rows[0]["batch_id"] = "\t=1+1"
        b0 = next(r for r in bank_rows if r["bank_txn_id"] == "TXN-C001")
        b0["bank_reference"] = "\r-1"
        exception_rows[0]["related_id"] = "  @SUM"
        xlsx = self.tmp / "literal_leading.xlsx"
        write_workbook(xlsx, base["summary"], payout_rows, bank_rows, exception_rows, base["component_rows"])
        wb = load_workbook(xlsx, data_only=False)
        ws = wb["Payout_Recon"]
        headers = [c.value for c in ws[1]]
        pid_cell = next(ws.cell(row=r, column=headers.index("payout_id") + 1).value for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=headers.index("payout_id") + 1).value)
        self.assertEqual(pid_cell, payout_rows[0]["payout_id"])
        row_idx = next(r for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=headers.index("payout_id") + 1).value == payout_rows[0]["payout_id"])
        c = ws.cell(row=row_idx, column=headers.index("batch_id") + 1)
        self.assertEqual((c.data_type, c.value), ("s", "\t=1+1"))
        ws = wb["Bank_Matches"]
        headers = [c.value for c in ws[1]]
        row_idx = next(r for r in range(2, ws.max_row + 1) if ws.cell(row=r, column=headers.index("bank_txn_id") + 1).value == "TXN-C001")
        c = ws.cell(row=row_idx, column=headers.index("bank_reference") + 1)
        self.assertEqual((c.data_type, c.value), ("s", "\r-1"))
        ws = wb["Exceptions"]
        found = [(c.data_type, c.value) for row in ws.iter_rows(min_row=2) for c in row if c.value == "  @SUM"]
        self.assertEqual(found, [("s", "  @SUM")])
        with zipfile.ZipFile(xlsx) as zf:
            for name in zf.namelist():
                if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                    xml = zf.read(name).decode("utf-8")
                    self.assertNotIn("<f>", xml)
                    self.assertNotIn("<f ", xml)
                    self.assertNotIn("<f/>", xml)

    def test_21_cli_output_path_errors_are_concise_exit_2(self) -> None:
        blocker = self.tmp / "not_a_directory.txt"
        blocker.write_text("user file, must remain untouched", encoding="utf-8")
        for out_arg in (blocker, blocker / "nested"):
            with self.subTest(output=str(out_arg)):
                proc = self.run_cli(CLEAN, out_arg, "--no-xlsx")
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")
                self.assertIn("ERROR:", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn("FileExistsError", proc.stderr)
                self.assertNotIn("NotADirectoryError", proc.stderr)
        self.assertEqual(blocker.read_text(encoding="utf-8"), "user file, must remain untouched")
        with self.assertRaises(OSError):
            run_recon(CLEAN, blocker, with_xlsx=False)
        with self.assertRaises(OSError):
            run_recon(CLEAN, blocker / "nested", with_xlsx=False)
        # Input-error contract preserved: exit 2 + ERROR, no traceback, no output created.
        proc = self.run_cli(self.tmp / "missing_input", self.tmp / "out_missing", "--no-xlsx")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ERROR:", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.tmp / "out_missing").exists())

    def test_22_order_components_only_include_unisolated_valid_events(self) -> None:
        result = self.run_input(DEMO)
        comps = result["component_rows"]
        keys = {(r["payout_id"], r["order_id"], r["event_type"]) for r in comps}
        self.assertNotIn(("P-3007", "O-3008", "sale"), keys)  # EV-3701 duplicates quarantined, absent
        self.assertFalse(any(r["order_id"] == "O-3007" for r in comps))  # EV-3901 unknown payout, absent
        self.assertFalse(any(r["payout_id"] == "P-3006" for r in comps))  # missing evidence, not zero-filled
        self.assertIn(("P-3007", "O-3008", "fee"), keys)  # valid event shown as excluded partial evidence
        self.assertTrue(all(r["component_status"] in ("used_in_order_reconciliation", "partial_excluded_from_match") for r in comps))
        self.assertTrue(all("event_id" not in r for r in comps))
        ex_codes = {(r["code"], r["record_id"]) for r in result["exception_rows"]}
        self.assertIn(("DUPLICATE_EVENT_ID", "EV-3701"), ex_codes)
        self.assertIn(("EVENT_UNKNOWN_PAYOUT", "EV-3901"), ex_codes)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class RegressionAndSecurityTests(ReconTestCase):
    def test_12_strict_csv_rejects_unclosed_quote_and_malformed_row_widths(self) -> None:
        cases = {
            "orders.csv": 'O-BAD-1,2026-01-06,USD,"unterminated customer ref\n',
            "order_events.csv": 'EV-BAD-1,O-1001,2026-01-06,sale,1.00,USD,P-2001,"unterminated memo\n',
            "payouts.csv": 'P-9999,2026-01-09,B-99,1.00,USD,"0.00\n',
            "bank_deposits.csv": 'TXN-BAD-1,2026-01-10,1.00,USD,"unterminated reference\n',
        }
        for name, extra in cases.items():
            with self.subTest(file=name):
                self.fresh_clean()
                with (self.input_dir / name).open("a", encoding="utf-8", newline="") as handle:
                    handle.write(extra)
                with self.assertRaises(InputError) as ctx:
                    self.run_input()
                self.assertIn(name, str(ctx.exception))
                self.assertIn("CSV", str(ctx.exception))
                self.assertFalse((self.output_dir / "summary.json").exists())
                proc = self.run_cli(self.input_dir, self.output_dir, "--no-xlsx")
                self.assertEqual(proc.returncode, 2)
                self.assertIn("ERROR:", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertFalse((self.output_dir / "summary.json").exists())
        for width_case, extra in (("too_many", "O-BAD-2,2026-01-06,USD,SYN-CUST-999,EXTRA\n"),
                                  ("too_few", "O-BAD-3,2026-01-06,USD\n")):
            with self.subTest(width=width_case):
                self.fresh_clean()
                with (self.input_dir / "orders.csv").open("a", encoding="utf-8", newline="") as handle:
                    handle.write(extra)
                with self.assertRaises(InputError) as ctx:
                    self.run_input()
                self.assertIn("orders.csv", str(ctx.exception))
                self.assertIn("列数", str(ctx.exception))
                self.assertFalse((self.output_dir / "summary.json").exists())

    def test_13_invalid_bank_rows_block_referenced_payout_only(self) -> None:
        # Case A: one valid matching deposit + one invalid bank row referencing P-2001.
        self.fresh_clean()
        rows = read_csv(self.input_dir / "bank_deposits.csv")
        rows.append({"bank_txn_id": "TXN-BAD-A", "value_date": "not-a-date", "amount": "236.99",
                     "currency": "USD", "bank_reference": "PAYOUT P-2001"})
        write_csv(self.input_dir / "bank_deposits.csv", rows)
        result = self.run_input()
        c = result["summary"]["counts"]
        self.assertFalse(result["summary"]["fully_reconciled"])
        self.assertIn(("bank", "INVALID_BANK_ROW", "TXN-BAD-A"), self.codes(result))
        self.assertIn(("bank", "BANK_PAYOUT_EVIDENCE_BLOCKED", "TXN-C001"), self.codes(result))
        self.assertNotIn(("bank", "PAYOUT_BANK_UNMATCHED", "P-2001"), self.codes(result))
        by_id = {r["payout_id"]: r for r in result["payout_rows"]}
        p = by_id["P-2001"]
        self.assertEqual((p["order_status"], p["bank_status"], p["bank_txn_id"]), ("MATCHED_EXACT", "MANUAL_REVIEW", ""))
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-C001"]["status"], bank["TXN-C001"]["referenced_payout_id"]), ("MANUAL_REVIEW", "P-2001"))
        self.assertTrue(bank["TXN-C001"]["detail"].startswith("payout P-2001 另有重复/歧义银行证据"))
        self.assertEqual((bank["TXN-BAD-A"]["status"], bank["TXN-BAD-A"]["bank_amount"], bank["TXN-BAD-A"]["referenced_payout_id"]), ("MANUAL_REVIEW", "", ""))
        self.assertEqual((bank["TXN-C002"]["status"], bank["TXN-C003"]["status"], bank["TXN-C004"]["status"]), ("MATCHED", "MATCHED", "MATCHED"))
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_unmatched"], c["payouts_bank_manual_review"]), (3, 0, 1))
        self.assertEqual((c["bank_deposits_raw_rows"], c["bank_matched"], c["bank_unmatched"], c["bank_manual_review"]), (5, 3, 0, 2))
        self.assertEqual(c["exceptions_total"], 2)
        blocked = next(r for r in result["exception_rows"] if r["code"] == "BANK_PAYOUT_EVIDENCE_BLOCKED")
        self.assertEqual((blocked["record_id"], blocked["row_refs"]), ("TXN-C001", "2"))
        invalid = next(r for r in result["exception_rows"] if r["code"] == "INVALID_BANK_ROW")
        self.assertEqual((invalid["record_id"], invalid["row_refs"], invalid["related_id"]), ("TXN-BAD-A", "6", "P-2001"))
        # Case B: only an invalid referenced row -> MANUAL_REVIEW, never UNMATCHED.
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", value_date="not-a-date")
        result = self.run_input()
        self.assertEqual(self.codes(result), [("bank", "INVALID_BANK_ROW", "TXN-C001")])
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["bank_status"], p["bank_txn_id"], p["order_status"]), ("MANUAL_REVIEW", "", "MATCHED_EXACT"))
        c = result["summary"]["counts"]
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_unmatched"], c["payouts_bank_manual_review"]), (3, 0, 1))
        self.assertEqual((c["bank_matched"], c["bank_unmatched"], c["bank_manual_review"]), (3, 0, 1))
        self.assertFalse(result["summary"]["fully_reconciled"])
        # Case C: invalid bank row whose reference is unknown/unparseable blocks no payout.
        self.fresh_clean()
        rows = read_csv(self.input_dir / "bank_deposits.csv")
        rows.append({"bank_txn_id": "TXN-BAD-U", "value_date": "2026-01-10", "amount": "not-money",
                     "currency": "USD", "bank_reference": "COUNTER CREDIT 9999"})
        write_csv(self.input_dir / "bank_deposits.csv", rows)
        result = self.run_input()
        self.assertEqual(self.codes(result), [("bank", "INVALID_BANK_ROW", "TXN-BAD-U")])
        c = result["summary"]["counts"]
        self.assertEqual((c["payouts_bank_matched"], c["payouts_bank_unmatched"], c["payouts_bank_manual_review"]), (4, 0, 0))
        self.assertEqual((c["bank_matched"], c["bank_unmatched"], c["bank_manual_review"]), (4, 0, 1))
        self.assertTrue(all(r["bank_status"] == "MATCHED" for r in result["payout_rows"]))
        self.assertFalse(result["summary"]["fully_reconciled"])

    def test_14_money_bounds_precision_and_grammar(self) -> None:
        # Report regression: 10^28 + 0.0001 must never be silently rounded into a fake match.
        self.fresh_clean()
        edit_row(self.input_dir / "order_events.csv", "event_id", "EV-1001", amount="10000000000000000000000000000.0001")
        result = self.run_input()
        self.assertFalse(result["summary"]["fully_reconciled"])
        self.assertIn(("orders", "INVALID_EVENT", "EV-1001"), self.codes(result))
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_status"], p["order_net"], p["order_difference"]), ("MANUAL_REVIEW", "", ""))
        self.assertNotEqual(result["summary"]["amounts_by_currency"]["USD"]["valid_events_net"], "10000000000000000000000000000.00")
        # Out-of-contract amounts in payout/bank rows are quarantined, never matched.
        self.fresh_clean()
        edit_row(self.input_dir / "payouts.csv", "payout_id", "P-2001", amount="10000000000000000000000000000.00")
        result = self.run_input()
        self.assertIn(("payout", "INVALID_PAYOUT", "P-2001"), self.codes(result))
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual((p["order_status"], p["bank_status"]), ("MANUAL_REVIEW", "MANUAL_REVIEW"))
        self.assertFalse(result["summary"]["fully_reconciled"])
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", amount="10000000000000000000000000000.00")
        result = self.run_input()
        self.assertIn(("bank", "INVALID_BANK_ROW", "TXN-C001"), self.codes(result))
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2001")
        self.assertEqual(p["bank_status"], "MANUAL_REVIEW")
        self.assertFalse(result["summary"]["fully_reconciled"])
        # Scientific notation / exponent forms rejected in every row field.
        for field_file, key, edit_val, field, bad_value, expected in (
            ("order_events.csv", "event_id", "EV-1001", "amount", "1E+2", ("orders", "INVALID_EVENT", "EV-1001")),
            ("order_events.csv", "event_id", "EV-1002", "amount", "1E+100000000", ("orders", "INVALID_EVENT", "EV-1002")),
            ("payouts.csv", "payout_id", "P-2001", "amount", "1e2", ("payout", "INVALID_PAYOUT", "P-2001")),
            ("payouts.csv", "payout_id", "P-2001", "rounding_adjustment", "0E-4", ("payout", "INVALID_PAYOUT", "P-2001")),
            ("bank_deposits.csv", "bank_txn_id", "TXN-C001", "amount", "1e2", ("bank", "INVALID_BANK_ROW", "TXN-C001")),
        ):
            with self.subTest(file=field_file, value=bad_value):
                self.fresh_clean()
                edit_row(self.input_dir / field_file, key, edit_val, **{field: bad_value})
                result = self.run_input()
                self.assertIn(expected, self.codes(result))
                self.assertFalse(result["summary"]["fully_reconciled"])
        for bad_money in ("1E+100000000", "1e-2", "1_000.00", "1000000000000000.00", "1.00000", "+1.00", "1.", ".5", "NaN", "Infinity", "1,000.00"):
            with self.subTest(bad_money=bad_money):
                with self.assertRaises(ValueError):
                    parse_decimal_value(bad_money, max_places=4)
        for bad_tol in ("1e-2", "1E+2", "1000000000000000.00", "0.00001", "abc"):
            with self.subTest(tolerance=bad_tol):
                with self.assertRaises(InputError):
                    run_recon(CLEAN, self.tmp / ("tol_" + bad_tol.replace("+", "p").replace(".", "_")), tolerance=bad_tol, with_xlsx=False)
        # Max-size bounded fixed-decimal values: sums/subtractions keep exact sub-cent digits.
        self.fresh_clean()
        edit_row(self.input_dir / "order_events.csv", "event_id", "EV-1018", amount="999999999999999.9999")
        edit_row(self.input_dir / "order_events.csv", "event_id", "EV-1019", amount="999999999999999.9999")
        edit_row(self.input_dir / "order_events.csv", "event_id", "EV-1020", amount="-0.0001")
        result = self.run_input()
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2004")
        self.assertEqual(p["order_net"], "1999999999999999.9997")
        self.assertEqual(p["order_difference"], "-1999999999999887.4797")
        self.assertEqual(p["order_status"], "MANUAL_REVIEW")
        self.assertFalse(result["summary"]["fully_reconciled"])

    def test_15_dates_strict_iso_only(self) -> None:
        for bad in ("20260105", "2026-W01-1", "2026-1-5", "2026/01/05", "2026-01-05T00:00:00", "2026-02-30", "05-01-2026"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_iso_date(bad)
        for file_name, key, value, updates, expected in (
            ("orders.csv", "order_id", "O-1001", {"order_date": "20260105"}, ("orders", "INVALID_ORDER", "O-1001")),
            ("order_events.csv", "event_id", "EV-1001", {"event_date": "20260105"}, ("orders", "INVALID_EVENT", "EV-1001")),
            ("payouts.csv", "payout_id", "P-2001", {"payout_date": "20260106"}, ("payout", "INVALID_PAYOUT", "P-2001")),
            ("bank_deposits.csv", "bank_txn_id", "TXN-C001", {"value_date": "20260106"}, ("bank", "INVALID_BANK_ROW", "TXN-C001")),
        ):
            with self.subTest(file=file_name):
                self.fresh_clean()
                edit_row(self.input_dir / file_name, key, value, **updates)
                result = self.run_input()
                self.assertIn(expected, self.codes(result))
                self.assertFalse(result["summary"]["fully_reconciled"])

    def test_16_payout_id_contract_and_standalone_bank_tokens(self) -> None:
        for good in ("P-2001", "PAYOUT-1001", "INV_2026", "SETTLEMENT-0001", "AB-001"):
            self.assertTrue(valid_payout_id(good), good)
        for bad in ("P.1", "P/1", "P:1", "P#1", "1031", "1", "P-1", "P-01", "P-ABC", "PAYOUT", "P 2001",
                    "结算-0001", "p-2001", "P--001", "_P-001", "P-" + "1" * 25, "A" * 13 + "-001"):
            self.assertFalse(valid_payout_id(bad), bad)
        # Report case 1: P.1 referenced as PAYOUT P.1 -> rejected early as InputError, no green output.
        self.fresh_clean()
        replace_payout_id_in_tables(self.input_dir, "P-2001", "P.1")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference="PAYOUT P.1")
        with self.assertRaises(InputError) as ctx:
            self.run_input()
        self.assertIn("payout_id", str(ctx.exception))
        self.assertIn("P.1", str(ctx.exception))
        self.assertFalse((self.output_dir / "summary.json").exists())
        proc = self.run_cli(self.input_dir, self.output_dir, "--no-xlsx")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ERROR:", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.output_dir / "summary.json").exists())
        # Report case 2: numeric 1031 with COUNTER CREDIT 1031 -> invalid ID rejected, never matched.
        self.fresh_clean()
        replace_payout_id_in_tables(self.input_dir, "P-2001", "1031")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference="COUNTER CREDIT 1031")
        with self.assertRaises(InputError) as ctx:
            self.run_input()
        self.assertIn("1031", str(ctx.exception))
        proc = self.run_cli(self.input_dir, self.output_dir, "--no-xlsx")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("ERROR:", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.output_dir / "summary.json").exists())
        # Invalid payout_id in an event field is also rejected lexically.
        self.fresh_clean()
        edit_row(self.input_dir / "order_events.csv", "event_id", "EV-1001", payout_id="1031")
        with self.assertRaises(InputError):
            self.run_input()
        # Valid alternative structured IDs still work end-to-end.
        self.fresh_clean()
        replace_payout_id_in_tables(self.input_dir, "P-2001", "PAYOUT-1001")
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C001", bank_reference="PAYOUT:PAYOUT-1001")
        result = self.run_input()
        self.assertTrue(result["summary"]["fully_reconciled"])
        self.assertTrue(any(r["payout_id"] == "PAYOUT-1001" and r["bank_status"] == "MATCHED" for r in result["payout_rows"]))
        # Bank extraction remains exact standalone token only (no substring/fuzzy guesses).
        self.fresh_clean()
        edit_row(self.input_dir / "bank_deposits.csv", "bank_txn_id", "TXN-C002", bank_reference="REF P-20020 PAYOUT P-2002X XP-2002")
        result = self.run_input()
        bank = {r["bank_txn_id"]: r for r in result["bank_rows"]}
        self.assertEqual((bank["TXN-C002"]["status"], bank["TXN-C002"]["referenced_payout_id"]), ("UNMATCHED", ""))
        self.assertIn(("bank", "BANK_MISSING_REFERENCE", "TXN-C002"), self.codes(result))
        p = next(r for r in result["payout_rows"] if r["payout_id"] == "P-2002")
        self.assertEqual(p["bank_status"], "UNMATCHED")

