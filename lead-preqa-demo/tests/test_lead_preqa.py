from __future__ import annotations

import ast
import copy
import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import lead_preqa as q

DEFAULT_RULES_PATH = ROOT / "sample_data" / "rules.json"
DEFAULT_RULES_DICT = json.loads(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))
DEFAULT_RULES_OBJ = q.validate_rules_object(copy.deepcopy(DEFAULT_RULES_DICT))
CLEAN_INPUT = ROOT / "sample_data" / "clean_leads.csv"
DEMO_INPUT = ROOT / "sample_data" / "demo_leads.csv"
HEADER = ["record_id", "full_name", "company", "email", "phone", "client_note"]


def rel(path: Path) -> str:
    """Use a relative path for sample files; test temp files live outside the sample."""
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(path)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table_text(rows: list[list[str]], delimiter: str = ",", lineterminator: str = "\n") -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator=lineterminator)
    writer.writerows(rows)
    return buffer.getvalue()


def read_exceptions(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_summary_csv(path: Path) -> dict[str, str]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    return {row[0]: row[1] for row in rows[1:]}


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "lead_preqa.py", *[str(arg) for arg in args]],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


class LeadPreQABase(unittest.TestCase):
    def setUp(self) -> None:
        # Each test owns a unique system-temp directory. Nothing is shared between
        # test classes or concurrent test processes, and TemporaryDirectory cleans it up.
        temp_dir = tempfile.TemporaryDirectory(prefix="lead_preqa_test_")
        self.addCleanup(temp_dir.cleanup)
        self.tmp = Path(temp_dir.name)

    def write_file(self, name: str, content: str | bytes) -> Path:
        target = self.tmp / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_bytes(content.encode("utf-8"))
        return target

    def write_rules(self, name: str = "rules.json", **changes: object) -> Path:
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj.update(changes)
        return self.write_file(name, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")

    def run_sample_or_paths(
        self,
        input_path: Path,
        out_dir: Path,
        *,
        rules_path: Path | None = None,
        workbook: Path | None = None,
        sheet: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        args = [
            "--input",
            rel(input_path),
            "--rules",
            rel(rules_path or DEFAULT_RULES_PATH),
            "--out-dir",
            rel(out_dir),
        ]
        if workbook is not None:
            args += ["--workbook", rel(workbook)]
        if sheet is not None:
            args += ["--sheet", sheet]
        return run_cli(*args)

    def evaluate_text(
        self,
        content: str | bytes,
        *,
        rules: q.Rules | None = None,
        name: str = "input.csv",
    ) -> list[q.Finding]:
        path = self.write_file(name, content)
        return q.evaluate_table(q.load_table(path), rules or DEFAULT_RULES_OBJ)


class SampleAndCliTests(LeadPreQABase):
    def assert_summary_csv_matches_json(self, summary: dict[str, object], out_dir: Path) -> None:
        with (out_dir / "summary.csv").open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], ["metric", "value"])
        metrics = {row[0]: row[1] for row in rows[1:]}
        for key in (
            "ruleset_name",
            "ruleset_version",
            "input_file",
            "input_sha256",
            "ruleset_sha256",
            "total_data_rows",
            "rows_with_findings",
            "clean_rows_no_findings",
            "finding_count",
        ):
            expected = summary[key]
            rendered = q.neutralize_csv_text(str(expected)) if isinstance(expected, str) else str(expected)
            self.assertEqual(metrics[key], rendered, key)
        self.assertEqual(
            metrics["input_sheet"],
            "" if summary["input_sheet"] is None else q.neutralize_csv_text(str(summary["input_sheet"])),
        )
        for severity in q.SEVERITIES:
            self.assertEqual(metrics[f"severity_{severity}"], str(summary["severity_counts"][severity]))
        for code in q.RULE_ORDER:
            self.assertEqual(metrics[f"code_{code}"], str(summary["finding_counts_by_code"][code]))

    def test_clean_sample_cli_zero_findings(self) -> None:
        out_dir = self.tmp / "clean_out"
        workbook = out_dir / "findings.xlsx"
        completed = self.run_sample_or_paths(CLEAN_INPUT, out_dir, workbook=workbook)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        self.assertIn("with no findings under this ruleset", completed.stdout)
        self.assertIn("Findings: 0", completed.stdout)

        with (out_dir / "exceptions.csv").open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows, [list(q.EXCEPTION_COLUMNS)])
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["total_data_rows"], 6)
        self.assertEqual(summary["rows_with_findings"], 0)
        self.assertEqual(summary["clean_rows_no_findings"], 6)
        self.assertEqual(summary["finding_count"], 0)
        self.assertEqual(summary["finding_counts_by_code"], {code: 0 for code in q.RULE_ORDER})
        self.assertEqual(summary["severity_counts"], {"high": 0, "medium": 0, "low": 0})
        self.assertEqual(summary["clean_definition"], q.CLEAN_DEFINITION)
        self.assertIn("does not mean verified", summary["clean_definition"])
        self.assertEqual(summary["input_file"], "clean_leads.csv")
        self.assertIsNone(summary["input_sheet"])
        self.assertEqual(summary["input_sha256"], sha256_file(CLEAN_INPUT))
        self.assertEqual(summary["ruleset_sha256"], sha256_file(DEFAULT_RULES_PATH))
        self.assert_summary_csv_matches_json(summary, out_dir)
        self.assertTrue(workbook.is_file())
        self.assertGreater(workbook.stat().st_size, 1000)

    def test_demo_sample_cli_exact_findings_and_counts(self) -> None:
        out_dir = self.tmp / "demo_out"
        workbook = out_dir / "findings.xlsx"
        completed = self.run_sample_or_paths(DEMO_INPUT, out_dir, workbook=workbook)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Checked 14 data rows: 11 with findings; 3 with no findings under this ruleset.", completed.stdout)
        self.assertIn("Findings: 11 (high=6, medium=4, low=1)", completed.stdout)

        with DEMO_INPUT.open("r", encoding="utf-8", newline="") as handle:
            raw_rows = list(csv.DictReader(handle))
        self.assertEqual(len(raw_rows), 14)
        self.assertEqual(raw_rows[1]["email"], "  rowan.pike@CopperKettle.test  ")
        self.assertEqual(raw_rows[5]["email"], "  June.Alder@Example.com  ")
        self.assertEqual(raw_rows[7]["email"], "   ")
        self.assertEqual(raw_rows[10]["phone"], "+1 555 010 0110")
        self.assertEqual(raw_rows[11]["phone"], "+1-555-010-0110")

        expected = [
            ("RECORD_ID_DUPLICATE", "high", "L-3001", "2;3", "record_id", raw_rows[0]["record_id"]),
            ("EMAIL_DUPLICATE", "medium", "L-3001", "2;3", "email", " | ".join([raw_rows[0]["email"], raw_rows[1]["email"]])),
            ("REQUIRED_FIELD_MISSING", "high", "L-3002", "4", "company", ""),
            ("EMAIL_SYNTAX", "medium", "L-3003", "5", "email", "lark.winslow@@malformed.invalid"),
            ("EMAIL_DUPLICATE", "medium", "L-3005 | L-3006", "7;8", "email", " | ".join([raw_rows[5]["email"], raw_rows[6]["email"]])),
            ("REQUIRED_FIELD_MISSING", "high", "L-3007", "9", "email", "   "),
            ("RECORD_ID_DUPLICATE", "high", "L-3008", "10;11", "record_id", "L-3008"),
            ("FIELD_CONFLICT", "high", "L-3008", "10;11", "company", "Juniper Field Sensors | Juniper Field Sensor Co."),
            ("EMAIL_DUPLICATE", "medium", "L-3008", "10;11", "email", "hollis.fenwick@juniperfields.test"),
            ("FIELD_CONFLICT", "high", "L-3008", "10;11", "phone", "'+1 555 010 0108 | +1 555 010 0109"),
            ("PHONE_FORMAT_VARIANT", "low", "L-3009 | L-3010", "12;13", "phone", "'+1 555 010 0110 | +1-555-010-0110"),
        ]
        rows = read_exceptions(out_dir / "exceptions.csv")
        actual = [
            (row["code"], row["severity"], row["record_id"], row["row_numbers"], row["field"], row["raw_value"])
            for row in rows
        ]
        self.assertEqual(actual, expected)
        self.assertEqual(len(rows), 11)
        self.assertEqual({row["field"] for row in rows if row["field"] == "client_note"}, set())
        syntax_row = next(row for row in rows if row["code"] == "EMAIL_SYNTAX")
        self.assertIn("not a deliverability or RFC-validity verdict", syntax_row["message"])
        phone_row = next(row for row in rows if row["code"] == "PHONE_FORMAT_VARIANT")
        self.assertIn("not a phone-number validity check", phone_row["message"])
        self.assertEqual([row["severity"] for row in rows if row["code"] == "PHONE_FORMAT_VARIANT"], ["low"])

        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["total_data_rows"], 14)
        self.assertEqual(summary["rows_with_findings"], 11)
        self.assertEqual(summary["clean_rows_no_findings"], 3)
        self.assertEqual(summary["finding_count"], 11)
        self.assertEqual(
            summary["finding_counts_by_code"],
            {
                "RECORD_ID_DUPLICATE": 2,
                "FIELD_CONFLICT": 2,
                "REQUIRED_FIELD_MISSING": 2,
                "EMAIL_SYNTAX": 1,
                "EMAIL_DUPLICATE": 3,
                "PHONE_FORMAT_VARIANT": 1,
            },
        )
        self.assertEqual(summary["severity_counts"], {"high": 6, "medium": 4, "low": 1})
        self.assertEqual(summary["input_file"], "demo_leads.csv")
        self.assertEqual(summary["input_sha256"], sha256_file(DEMO_INPUT))
        self.assertEqual(summary["ruleset_sha256"], sha256_file(DEFAULT_RULES_PATH))
        self.assert_summary_csv_matches_json(summary, out_dir)

        findings_rows = {int(row["row_numbers"].split(";")[0]) for row in rows}
        touched = {number for row in rows for number in map(int, row["row_numbers"].split(";"))}
        self.assertEqual(findings_rows, {2, 4, 5, 7, 9, 10, 12})
        self.assertEqual(touched, {2, 3, 4, 5, 7, 8, 9, 10, 11, 12, 13})
        self.assertEqual(set(range(2, 16)) - touched, {6, 14, 15})
        self.assertTrue(workbook.is_file())

    def test_sample_data_files_unchanged_by_cli(self) -> None:
        before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted((ROOT / "sample_data").iterdir())}
        out1 = self.tmp / "out1"
        out2 = self.tmp / "out2"
        self.assertEqual(self.run_sample_or_paths(CLEAN_INPUT, out1, workbook=out1 / "findings.xlsx").returncode, 0)
        self.assertEqual(self.run_sample_or_paths(DEMO_INPUT, out2, workbook=out2 / "findings.xlsx").returncode, 0)
        after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted((ROOT / "sample_data").iterdir())}
        self.assertEqual(before, after)

    def test_input_file_unchanged_for_temp_copy(self) -> None:
        input_dir = self.tmp / "client_input"
        input_dir.mkdir()
        input_copy = input_dir / "lead_export.csv"
        rules_copy = input_dir / "rules_private.json"
        input_copy.write_bytes(DEMO_INPUT.read_bytes())
        rules_copy.write_bytes(DEFAULT_RULES_PATH.read_bytes())
        baseline = {p.name: p.read_bytes() for p in sorted(input_dir.iterdir())}
        out_dir = self.tmp / "qa_output"
        completed = run_cli(
            "--input", rel(input_copy),
            "--rules", rel(rules_copy),
            "--out-dir", rel(out_dir),
            "--workbook", rel(out_dir / "report.xlsx"),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(baseline, {p.name: p.read_bytes() for p in sorted(input_dir.iterdir())})
        for name in ("exceptions.csv", "summary.json", "summary.csv", "report.xlsx"):
            self.assertTrue((out_dir / name).is_file(), name)

    def test_deterministic_reruns_all_artifacts_match(self) -> None:
        for label, input_path in (("clean", CLEAN_INPUT), ("demo", DEMO_INPUT)):
            with self.subTest(label=label):
                runs: list[dict[str, bytes]] = []
                for run_number in (1, 2):
                    out_dir = self.tmp / f"{label}_run{run_number}"
                    completed = self.run_sample_or_paths(input_path, out_dir, workbook=out_dir / "findings.xlsx")
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    runs.append(
                        {
                            name: (out_dir / name).read_bytes()
                            for name in ("exceptions.csv", "summary.json", "summary.csv", "findings.xlsx")
                        }
                    )
                self.assertEqual(runs[0], runs[1])
                self.assertEqual(runs[0]["summary.json"], runs[1]["summary.json"])

    def test_summary_csv_and_json_cover_all_required_metrics(self) -> None:
        out_dir = self.tmp / "summary_check"
        completed = self.run_sample_or_paths(DEMO_INPUT, out_dir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assert_summary_csv_matches_json(summary, out_dir)
        metrics = read_summary_csv(out_dir / "summary.csv")
        self.assertEqual(metrics["severity_high"], "6")
        self.assertEqual(metrics["severity_medium"], "4")
        self.assertEqual(metrics["severity_low"], "1")
        self.assertEqual(metrics["code_EMAIL_DUPLICATE"], "3")
        self.assertFalse((out_dir / "findings.xlsx").exists())

    def test_output_collision_guard_refuses_to_overwrite_input(self) -> None:
        out_dir = self.tmp / "collision_out"
        out_dir.mkdir()
        input_path = out_dir / "exceptions.csv"
        safe_csv = table_text([HEADER, ["L-1", "Avery Linden", "Northwind Components", "avery@example.test", "+1 555 010 0200", "note"]])
        input_path.write_text(safe_csv, encoding="utf-8")
        before = input_path.read_bytes()
        completed = run_cli("--input", rel(input_path), "--rules", rel(DEFAULT_RULES_PATH), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Refusing to overwrite an input or rules file", completed.stderr)
        self.assertEqual(input_path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in out_dir.iterdir()), ["exceptions.csv"])

        safe_input = self.tmp / "safe_input.csv"
        safe_input.write_text(safe_csv, encoding="utf-8")
        input_before = safe_input.read_bytes()
        other_out = self.tmp / "other_out"
        completed = run_cli(
            "--input", rel(safe_input),
            "--rules", rel(DEFAULT_RULES_PATH),
            "--out-dir", rel(other_out),
            "--workbook", rel(safe_input),
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Refusing to overwrite an input or rules file", completed.stderr)
        self.assertEqual(safe_input.read_bytes(), input_before)
        self.assertFalse(other_out.exists())


class RulesAndInputErrorTests(LeadPreQABase):
    def test_rules_schema_rejections(self) -> None:
        cases: list[tuple[str, object, str]] = []
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        del obj["record_id_field"]
        cases.append(("missing key", obj, "missing key"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["extra_knob"] = True
        cases.append(("unknown key", obj, "unknown key"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["required_fields"] = "record_id"
        cases.append(("wrong list type", obj, "must be a JSON array"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["required_fields"] = []
        cases.append(("empty required_fields", obj, "must not be empty"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["email_fields"] = ["email", "email"]
        cases.append(("duplicate fields", obj, "duplicate field names"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["required_fields"] = ["full_name", "company", "email"]
        cases.append(("record id not required", obj, "record_id_field must be included"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        del obj["severities"]["EMAIL_SYNTAX"]
        cases.append(("missing severity", obj, "missing EMAIL_SYNTAX"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["severities"]["UNKNOWN_RULE"] = "low"
        cases.append(("unknown severity code", obj, "unknown UNKNOWN_RULE"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["severities"]["EMAIL_SYNTAX"] = "urgent"
        cases.append(("bad severity value", obj, "must be one of high, medium, low"))
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["ruleset_name"] = "   "
        cases.append(("blank ruleset name", obj, "non-empty string"))
        for label, payload, needle in cases:
            with self.subTest(label=label):
                with self.assertRaises(q.RulesError) as captured:
                    q.validate_rules_object(payload)
                self.assertIn(needle, str(captured.exception))
        for payload in ("[]", "null", '"text"', "12"):
            with self.subTest(payload=payload):
                with self.assertRaisesRegex(q.RulesError, "must be a JSON object"):
                    q.validate_rules_object(json.loads(payload))

    def test_rules_file_errors_and_cli_exit_code(self) -> None:
        malformed = self.write_file("bad_rules.json", "{ not valid json,")
        out_dir = self.tmp / "never_created"
        completed = run_cli("--input", "sample_data/clean_leads.csv", "--rules", rel(malformed), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("not valid JSON", completed.stderr)
        self.assertFalse(out_dir.exists())

        missing = self.tmp / "missing_rules.json"
        completed = run_cli("--input", "sample_data/clean_leads.csv", "--rules", rel(missing), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Rules file not found", completed.stderr)
        self.assertFalse(out_dir.exists())

        bad_severity = self.write_rules("bad_severity.json")
        payload = json.loads(bad_severity.read_text(encoding="utf-8"))
        payload["severities"]["EMAIL_SYNTAX"] = "urgent"
        bad_severity.write_text(json.dumps(payload), encoding="utf-8")
        completed = run_cli("--input", "sample_data/clean_leads.csv", "--rules", rel(bad_severity), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Severity for EMAIL_SYNTAX", completed.stderr)
        self.assertFalse(out_dir.exists())

    def test_severity_mapping_is_configurable(self) -> None:
        severities = copy.deepcopy(DEFAULT_RULES_DICT["severities"])
        severities["EMAIL_SYNTAX"] = "low"
        rules_path = self.write_rules("low_syntax.json", severities=severities)
        out_dir = self.tmp / "low_syntax_out"
        completed = self.run_sample_or_paths(DEMO_INPUT, out_dir, rules_path=rules_path)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows = read_exceptions(out_dir / "exceptions.csv")
        self.assertEqual(next(row for row in rows if row["code"] == "EMAIL_SYNTAX")["severity"], "low")
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["severity_counts"], {"high": 6, "medium": 3, "low": 2})
        self.assertEqual(summary["finding_counts_by_code"]["EMAIL_SYNTAX"], 1)

    def test_empty_optional_lists_disable_checks_and_narrow_required_columns(self) -> None:
        rules_path = self.write_rules(
            "minimal_rules.json",
            required_fields=["record_id", "company"],
            email_fields=[],
            conflict_fields=[],
            phone_fields=[],
        )
        content = "record_id,company\nR-1,Northwind Components\nR-2,Northwind Components\n"
        input_path = self.write_file("minimal.csv", content)
        out_dir = self.tmp / "minimal_out"
        completed = self.run_sample_or_paths(input_path, out_dir, rules_path=rules_path)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(read_exceptions(out_dir / "exceptions.csv"), [])
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["total_data_rows"], 2)
        self.assertEqual(summary["finding_count"], 0)
        self.assertEqual(summary["finding_counts_by_code"]["EMAIL_DUPLICATE"], 0)

    def test_blank_files_and_template_errors_fail_closed(self) -> None:
        valid_row = ["L-1", "Avery Linden", "Northwind Components", "avery@example.test", "+1 555 010 0200", "note"]
        cases: list[tuple[str, str | bytes, str]] = [
            ("zero bytes", "", "empty"),
            ("bom only", "\ufeff", "empty"),
            ("whitespace only", "  \n\t\n", "empty"),
            ("header only", table_text([HEADER]), "no non-empty data rows"),
            ("header plus blank rows", table_text([HEADER, [], ["", "  ", ""]]), "no non-empty data rows"),
            ("leading blank line", "\n" + table_text([HEADER, valid_row]), "Header row is empty"),
            ("all empty headers", ",,,\nL-1,Avery,Northwind,avery@example.test\n", "Header row is empty"),
            ("empty header name", "record_id,,company,email,phone\n" + ",".join(valid_row[:5]) + "\n", "empty column name at position 2"),
            ("duplicate header", table_text([HEADER + ["email"], valid_row + ["duplicate@example.test"]]), "duplicate column name(s): email"),
            ("too many nonempty cells", table_text([HEADER, valid_row + ["extra", "value"]]), "Row 2 has more non-empty cells"),
            ("invalid utf8", b"record_id,company\n\xff,Northwind\n", "not valid UTF-8"),
            ("unterminated quote", 'record_id,company\nR-1,"Northwind\n', "Could not parse delimited input"),
        ]
        for index, (label, content, needle) in enumerate(cases):
            with self.subTest(label=label):
                input_path = self.write_file(f"bad_{index}.csv", content)
                out_dir = self.tmp / f"bad_out_{index}"
                completed = run_cli("--input", rel(input_path), "--rules", rel(DEFAULT_RULES_PATH), "--out-dir", rel(out_dir))
                self.assertEqual(completed.returncode, 2, completed.stdout)
                self.assertIn(needle.lower(), completed.stderr.lower())
                self.assertFalse(out_dir.exists())

        for suffix, content, needle in (
            ("notes.txt", "whatever", "Unsupported input extension"),
            ("missing.csv", None, "Input file not found"),
        ):
            with self.subTest(suffix=suffix):
                input_path = self.tmp / suffix
                if content is not None:
                    input_path.write_text(content, encoding="utf-8")
                out_dir = self.tmp / f"bad_ext_{suffix}"
                completed = run_cli("--input", rel(input_path), "--rules", rel(DEFAULT_RULES_PATH), "--out-dir", rel(out_dir))
                self.assertEqual(completed.returncode, 2)
                self.assertIn(needle.lower(), completed.stderr.lower())
                self.assertFalse(out_dir.exists())

    def test_missing_configured_columns_fail_closed_and_are_all_listed(self) -> None:
        input_path = self.write_file("missing_columns.csv", "record_id,full_name,company\nL-1,Avery,Northwind\n")
        out_dir = self.tmp / "missing_cols_out"
        completed = run_cli("--input", rel(input_path), "--rules", rel(DEFAULT_RULES_PATH), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Missing required column(s) in input header", completed.stderr)
        self.assertIn("email", completed.stderr)
        self.assertIn("phone", completed.stderr)
        self.assertFalse(out_dir.exists())

        custom_rules = self.write_rules(
            "custom_missing.json",
            record_id_field="lead_ref",
            required_fields=["lead_ref", "org"],
            email_fields=["email_addr"],
            conflict_fields=["org", "email_addr"],
            phone_fields=["phone_no"],
        )
        completed = run_cli("--input", rel(input_path), "--rules", rel(custom_rules), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        for column in ("lead_ref", "org", "email_addr", "phone_no"):
            self.assertIn(column, completed.stderr)
        self.assertFalse(out_dir.exists())

    def test_sheet_option_rejected_for_csv(self) -> None:
        out_dir = self.tmp / "sheet_csv_out"
        completed = run_cli(
            "--input", "sample_data/clean_leads.csv",
            "--rules", "sample_data/rules.json",
            "--out-dir", rel(out_dir),
            "--sheet", "Leads",
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("--sheet is only valid for .xlsx inputs", completed.stderr)
        self.assertFalse(out_dir.exists())


class EvaluationUnitTests(LeadPreQABase):
    def test_normalization_is_comparison_only(self) -> None:
        self.assertEqual(q.normalize_text("  A\u3000 B \t C  "), "A B C")
        self.assertEqual(q.normalize_text("ＡＢＣ"), "ABC")
        self.assertEqual(q.normalize_text("  Mixed Case  "), "Mixed Case")
        table = q.load_table(DEMO_INPUT)
        self.assertEqual(table.rows[1].values["email"], "  rowan.pike@CopperKettle.test  ")
        _ = q.evaluate_table(table, DEFAULT_RULES_OBJ)
        self.assertEqual(table.rows[1].values["email"], "  rowan.pike@CopperKettle.test  ")

    def test_email_syntax_screen_is_narrow_and_not_a_validity_verdict(self) -> None:
        acceptable = [
            "user@example.com",
            "First.Last+tag@sub.example.test",
            "  user@EXAMPLE.COM  ",
            "ｕｓｅｒ＠ｅｘａｍｐｌｅ．ｃｏｍ",
            "a_b-c%d@x-y.test",
        ]
        flagged = [
            "",
            "   ",
            "bad@@example.com",
            "plainaddress",
            "user@example",
            "user@.example.com",
            ".user@example.com",
            "user..name@example.com",
            "user name@example.com",
            "user@-bad.example.com",
            "user@bad-.example.com",
            "user@example..com",
            "user@example.c",
            '"quoted"@example.com',
            "用户@example.com",
            "a" * 65 + "@example.com",
            "a@" + "b" * 250 + ".com",
        ]
        for value in acceptable:
            with self.subTest(acceptable=value):
                self.assertTrue(q.has_acceptable_email_syntax(value))
        for value in flagged:
            with self.subTest(flagged=value):
                self.assertFalse(q.has_acceptable_email_syntax(value))

    def test_email_key_preserves_local_part_case_and_skips_ambiguous_values(self) -> None:
        self.assertEqual(q.email_comparison_key("  June.Alder@Example.com  "), "June.Alder@example.com")
        self.assertEqual(q.email_comparison_key("June.Alder@EXAMPLE.COM"), "June.Alder@example.com")
        self.assertNotEqual(q.email_comparison_key("June.Alder@example.com"), q.email_comparison_key("june.alder@example.com"))
        for ambiguous in ("", "   ", "bad@@example.com", "@example.com", "user@", "no-at.example.com"):
            with self.subTest(ambiguous=ambiguous):
                self.assertIsNone(q.email_comparison_key(ambiguous))

    def make_email_case(self, emails: list[str], name: str) -> list[q.Finding]:
        rows = [HEADER]
        for index, email in enumerate(emails, start=1):
            rows.append(
                [
                    f"E-{index}",
                    f"Person {index}",
                    f"Company {index}",
                    email,
                    f"+1 555 010 03{index:02d}",
                    "synthetic",
                ]
            )
        return self.evaluate_text(table_text(rows), name=name)

    def test_email_duplicates_whitespace_and_domain_case_only(self) -> None:
        findings = self.make_email_case(["June.Alder@example.com", "  June.Alder@Example.com  "], "email_dup.csv")
        self.assertEqual(len(findings), 1)
        finding = findings[0]
        self.assertEqual(finding.code, "EMAIL_DUPLICATE")
        self.assertEqual(finding.severity, "medium")
        self.assertEqual(finding.row_numbers, (2, 3))
        self.assertEqual(finding.field, "email")
        self.assertEqual(finding.record_id, "E-1 | E-2")
        self.assertEqual(finding.raw_value, "June.Alder@example.com |   June.Alder@Example.com  ")
        self.assertIn("Local-part case was preserved", finding.message)

        # Local-part case differs: deliberately not lowercased, so not flagged.
        self.assertEqual(self.make_email_case(["June.Alder@example.com", "june.alder@example.com"], "email_local_case.csv"), [])
        # Shared domain is not a duplicate when local parts differ.
        self.assertEqual(
            self.make_email_case(["june.alder@blueharbor.test", "other.person@blueharbor.test"], "email_shared_domain.csv"),
            [],
        )
        # Malformed values with ambiguous splits are a syntax finding, not a duplicate.
        malformed = self.make_email_case(["bad@@example.com", "  bad@@example.com  "], "email_malformed.csv")
        self.assertEqual(sorted(f.code for f in malformed), ["EMAIL_SYNTAX", "EMAIL_SYNTAX"])

    def test_email_duplicate_rule_is_within_each_configured_field(self) -> None:
        rules_path = self.write_rules(
            "two_email_fields.json",
            required_fields=["record_id", "company", "email"],
            email_fields=["email", "backup_email"],
            conflict_fields=["company"],
            phone_fields=[],
        )
        rules, _ = q.load_rules(rules_path)
        rows = [
            ["record_id", "company", "email", "backup_email"],
            ["T-1", "Northwind Components", "same@example.test", "other.one@example.test"],
            ["T-2", "Blue Harbor Plastics", "different@example.test", "other.one@example.test"],
        ]
        findings = self.evaluate_text(table_text(rows), rules=rules, name="two_email_fields.csv")
        self.assertEqual([(f.code, f.field, f.row_numbers) for f in findings], [("EMAIL_DUPLICATE", "backup_email", (2, 3))])

    def minimal_duplicate_conflict_rules(self, *, require_company: bool) -> q.Rules:
        obj = copy.deepcopy(DEFAULT_RULES_DICT)
        obj["required_fields"] = ["record_id", "company"] if require_company else ["record_id"]
        obj["email_fields"] = []
        obj["conflict_fields"] = ["company"]
        obj["phone_fields"] = []
        return q.validate_rules_object(obj)

    def test_duplicate_ids_vs_field_conflicts_are_differentiated(self) -> None:
        rules = self.minimal_duplicate_conflict_rules(require_company=True)
        header = "record_id,company\n"
        identical = self.evaluate_text(header + "R-1,Northwind Components\nR-1,Northwind Components\n", rules=rules, name="id_identical.csv")
        self.assertEqual([(f.code, f.field, f.row_numbers) for f in identical], [("RECORD_ID_DUPLICATE", "record_id", (2, 3))])
        whitespace_only = self.evaluate_text(
            header + "R-1,Northwind Components\nR-1,  Northwind   Components  \n", rules=rules, name="id_ws.csv"
        )
        self.assertEqual([f.code for f in whitespace_only], ["RECORD_ID_DUPLICATE"])
        conflict = self.evaluate_text(
            header + "R-1,Northwind Components\nR-1,Northwind Components Ltd\n", rules=rules, name="id_conflict.csv"
        )
        self.assertEqual([f.code for f in conflict], ["RECORD_ID_DUPLICATE", "FIELD_CONFLICT"])
        self.assertEqual(conflict[1].field, "company")
        self.assertEqual(conflict[1].row_numbers, (2, 3))
        self.assertEqual(conflict[1].raw_value, "Northwind Components | Northwind Components Ltd")
        self.assertIn("no value was chosen or corrected", conflict[1].message)
        case_diff = self.evaluate_text(
            header + "R-1,Northwind Components\nR-1,northwind components\n", rules=rules, name="id_case.csv"
        )
        self.assertEqual([f.code for f in case_diff], ["RECORD_ID_DUPLICATE", "FIELD_CONFLICT"])
        different_ids = self.evaluate_text(
            header + "R-1,Northwind Components\nR-2,Northwind Components\n", rules=rules, name="id_different.csv"
        )
        self.assertEqual(different_ids, [])
        rules_without_required_company = self.minimal_duplicate_conflict_rules(require_company=False)
        blank_not_conflict = self.evaluate_text(
            header + "R-1,Northwind Components\nR-1,\n", rules=rules_without_required_company, name="id_blank.csv"
        )
        self.assertEqual([f.code for f in blank_not_conflict], ["RECORD_ID_DUPLICATE"])

    def test_email_conflict_uses_same_key_and_local_part_is_not_lowercased(self) -> None:
        header = HEADER
        base = ["L-4001", "Rowan Pike", "Copper Kettle Foods", "Rowan.Pike@example.test", "+1 555 010 0400", "synthetic"]
        domain_case = [*base[:3], "Rowan.Pike@Example.test", *base[4:]]
        findings = self.evaluate_text(table_text([header, base, domain_case]), name="email_domain_case.csv")
        self.assertEqual([(f.code, f.field) for f in findings], [("RECORD_ID_DUPLICATE", "record_id"), ("EMAIL_DUPLICATE", "email")])
        local_case = [*base[:3], "rowan.pike@example.test", *base[4:]]
        findings = self.evaluate_text(table_text([header, base, local_case]), name="email_local_case_conflict.csv")
        self.assertEqual(
            [(f.code, f.field) for f in findings],
            [("RECORD_ID_DUPLICATE", "record_id"), ("FIELD_CONFLICT", "email")],
        )

    def test_phone_format_variant_is_low_severity_and_not_validity_check(self) -> None:
        rows = [
            HEADER,
            ["P-1", "Person One", "Northwind Components", "one@example.test", "+1 555 010 0500", "synthetic"],
            ["P-2", "Person Two", "Blue Harbor Plastics", "two@example.test", "+1-555-010-0500", "synthetic"],
        ]
        findings = self.evaluate_text(table_text(rows), name="phone_variant.csv")
        self.assertEqual(len(findings), 1)
        finding = findings[0]
        self.assertEqual((finding.code, finding.severity, finding.row_numbers, finding.field), ("PHONE_FORMAT_VARIANT", "low", (2, 3), "phone"))
        self.assertEqual(finding.record_id, "P-1 | P-2")
        self.assertEqual(finding.raw_value, "+1 555 010 0500 | +1-555-010-0500")
        self.assertIn("not a phone-number validity check", finding.message)
        same_format = [rows[0], rows[1], [*rows[2][:4], "+1 555 010 0500", "synthetic"]]
        self.assertEqual(self.evaluate_text(table_text(same_format), name="phone_same_format.csv"), [])
        different_digits = [rows[0], rows[1], [*rows[2][:4], "+1-555-010-0599", "synthetic"]]
        self.assertEqual(self.evaluate_text(table_text(different_digits), name="phone_diff_digits.csv"), [])
        three_rows = [*rows, ["P-3", "Person Three", "Cedar Finch Logistics", "three@example.test", "+1 555 010 0500", "synthetic"]]
        group_finding = self.evaluate_text(table_text(three_rows), name="phone_three.csv")
        self.assertEqual(len(group_finding), 1)
        self.assertEqual(group_finding[0].row_numbers, (2, 3, 4))
        self.assertEqual(group_finding[0].raw_value, "+1 555 010 0500 | +1-555-010-0500")

    def test_required_missing_includes_whitespace_only_and_empty_email_is_not_doubled(self) -> None:
        rows = [
            HEADER,
            ["M-1", "Avery Linden", "\u3000", "avery@example.test", "", "synthetic"],
            ["M-2", "Marin Quill", "Blue Harbor Plastics", " \t ", "+1 555 010 0601", "synthetic"],
        ]
        findings = self.evaluate_text(table_text(rows), name="missing.csv")
        self.assertEqual([(f.code, f.field, f.row_numbers, f.raw_value) for f in findings], [
            ("REQUIRED_FIELD_MISSING", "company", (2,), "\u3000"),
            ("REQUIRED_FIELD_MISSING", "email", (3,), " \t "),
        ])
        self.assertTrue(all(f.severity == "high" for f in findings))
        self.assertNotIn("EMAIL_SYNTAX", [f.code for f in findings])

    def test_phone_is_not_required_unless_configured_in_required_fields(self) -> None:
        rows = [HEADER, ["M-3", "Tobin Marsh", "Cedar Finch Logistics", "tobin@example.test", "", "synthetic"]]
        self.assertEqual(self.evaluate_text(table_text(rows), name="optional_phone.csv"), [])

    def test_row_numbers_with_blank_records_and_quoted_embedded_newline(self) -> None:
        content = (
            "record_id,full_name,company,email,phone,client_note\n"
            'L-1,Avery Linden,Northwind Components,avery@example.test,+1 555 010 0200,"first line\nsecond line"\n'
            "\n"
            "L-2,Marin Quill,,marin@example.test,+1 555 010 0201,row after blank\n"
        )
        input_path = self.write_file("embedded_newline.csv", content)
        table = q.load_table(input_path)
        self.assertEqual([row.row_number for row in table.rows], [2, 4])
        self.assertEqual(table.rows[0].values["client_note"], "first line\nsecond line")
        findings = q.evaluate_table(table, DEFAULT_RULES_OBJ)
        self.assertEqual([(f.code, f.row_numbers, f.field, f.raw_value) for f in findings], [
            ("REQUIRED_FIELD_MISSING", (4,), "company", ""),
        ])

    def test_tsv_with_bom_quotes_tabs_and_newlines(self) -> None:
        rows = [
            HEADER,
            ["T-1", "Avery Linden", "Northwind Components", "avery@example.test", "+1 555 010 0200", "note with\ttab\nand newline"],
            ["T-2", "Marin Quill", "Blue Harbor Plastics", "marin@example.test", "+1 555 010 0201", "plain"],
            ["T-3", "Tobin Marsh", "", "tobin@example.test", "+1 555 010 0202", "missing company"],
        ]
        content = "\ufeff" + table_text(rows, delimiter="\t")
        input_path = self.write_file("sample.tsv", content)
        out_dir = self.tmp / "tsv_out"
        completed = self.run_sample_or_paths(input_path, out_dir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows_out = read_exceptions(out_dir / "exceptions.csv")
        self.assertEqual([(r["code"], r["row_numbers"], r["field"], r["record_id"]) for r in rows_out], [
            ("REQUIRED_FIELD_MISSING", "4", "company", "T-3"),
        ])
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["total_data_rows"], 3)
        self.assertEqual(summary["clean_rows_no_findings"], 2)
        self.assertIsNone(summary["input_sheet"])
        table = q.load_table(input_path)
        self.assertEqual([row.row_number for row in table.rows], [2, 3, 4])
        self.assertEqual(table.rows[0].values["client_note"], "note with\ttab\nand newline")
        self.assertEqual(table.rows[1].values["client_note"], "plain")

    def test_custom_field_mapping_reordered_columns_and_finding_order(self) -> None:
        rules_path = self.write_rules(
            "mapped_rules.json",
            record_id_field="lead_ref",
            required_fields=["lead_ref", "org", "email_addr"],
            email_fields=["email_addr"],
            conflict_fields=["org", "email_addr", "phone_no"],
            phone_fields=["phone_no"],
        )
        csv_text = (
            "client_note,phone_no,org,email_addr,lead_ref\n"
            "r1,+1 555 010 0200,Northwind Components,map.user@example.test,LEAD-A\n"
            "r2,+1 555 010 0201,,map.other@example.test,LEAD-B\n"
            'r3,+1-555-010-0200,Blue Harbor Plastics,"  map.user@Example.test  ",LEAD-C\n'
        )
        input_path = self.write_file("mapped.csv", csv_text)
        with input_path.open("r", encoding="utf-8", newline="") as handle:
            parsed_rows = list(csv.DictReader(handle))
        out_dir = self.tmp / "mapped_out"
        completed = self.run_sample_or_paths(input_path, out_dir, rules_path=rules_path, workbook=out_dir / "report.xlsx")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows = read_exceptions(out_dir / "exceptions.csv")
        actual = [(r["code"], r["severity"], r["record_id"], r["row_numbers"], r["field"], r["raw_value"]) for r in rows]
        expected = [
            (
                "PHONE_FORMAT_VARIANT", "low", "LEAD-A | LEAD-C", "2;4", "phone_no",
                "'" + " | ".join([parsed_rows[0]["phone_no"], parsed_rows[2]["phone_no"]]),
            ),
            (
                "EMAIL_DUPLICATE", "medium", "LEAD-A | LEAD-C", "2;4", "email_addr",
                " | ".join([parsed_rows[0]["email_addr"], parsed_rows[2]["email_addr"]]),
            ),
            ("REQUIRED_FIELD_MISSING", "high", "LEAD-B", "3", "org", ""),
        ]
        self.assertEqual(actual, expected)
        self.assertNotIn("client_note", {r["field"] for r in rows})
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["total_data_rows"], 3)
        self.assertEqual(summary["rows_with_findings"], 3)
        self.assertEqual(summary["clean_rows_no_findings"], 0)
        self.assertEqual(summary["finding_count"], 3)
        self.assertEqual(summary["severity_counts"], {"high": 1, "medium": 1, "low": 1})


class CsvNeutralizationTests(LeadPreQABase):
    CONTROL_WHITESPACE = "\t\r\n\f\v"

    def assert_csv_text_safe(self, cell: str) -> None:
        self.assertTrue(cell == "" or not (cell[0] in "=+-@" or cell[0] in self.CONTROL_WHITESPACE), repr(cell))

    def test_neutralize_csv_text_helper_dangerous_and_safe_prefixes(self) -> None:
        dangerous = [
            "=1+1",
            "+SUM(A1)",
            "-2+3",
            "@SUM(A1)",
            " =1+1",
            "   +SUM(A1)",
            " -2",
            " @cmd",
            "\t=1+1",
            "\r=1+1",
            "\n=1+1",
            "\tplain",
            "\rplain",
            "\nplain",
            "\x0bplain",
            "\x0c=1",
            " \t-1",
            "\u00a0@cmd",
            "\u3000+cmd",
            " \t\r\nplain",
            "=HYPERLINK(\"https://example.invalid\")",
        ]
        for value in dangerous:
            with self.subTest(dangerous=value):
                neutralized = q.neutralize_csv_text(value)
                self.assertEqual(neutralized, "'" + value)
                self.assert_csv_text_safe(neutralized)
        safe = [
            "",
            "plain",
            "   ",
            "  rowan@example.test  ",
            "a=b",
            "x+y",
            "name@example.test",
            "2026-01-01",
            "Northwind Components - East",
            "a,b\"c",
            "\u00a0plain",
        ]
        for value in safe:
            with self.subTest(safe=value):
                self.assertEqual(q.neutralize_csv_text(value), value)
        with self.assertRaises(TypeError):
            q.neutralize_csv_text(123)  # type: ignore[arg-type]

    def test_exceptions_csv_neutralizes_all_text_columns_including_message(self) -> None:
        finding = q.Finding(
            code="EMAIL_SYNTAX",
            severity="medium",
            record_id="=ID()",
            row_numbers=(2, 3),
            field="+email",
            raw_value="@RAW",
            message='=HYPERLINK("https://example.invalid")',
        )
        second = q.Finding(
            code="REQUIRED_FIELD_MISSING",
            severity="high",
            record_id="-ID",
            row_numbers=(4,),
            field="\tcompany",
            raw_value="\r=RAW",
            message="  -SUM(1,1)",
        )
        raw_csv = q._exceptions_to_csv_bytes([finding, second]).decode("utf-8")
        rows = list(csv.reader(io.StringIO(raw_csv)))
        self.assertEqual(rows[0], list(q.EXCEPTION_COLUMNS))
        self.assertEqual(rows[1], [
            "EMAIL_SYNTAX",
            "medium",
            "'=ID()",
            "2;3",
            "'+email",
            "'@RAW",
            "'=HYPERLINK(\"https://example.invalid\")",
        ])
        self.assertEqual(rows[2], [
            "REQUIRED_FIELD_MISSING",
            "high",
            "'-ID",
            "4",
            "'\tcompany",
            "'\r=RAW",
            "'  -SUM(1,1)",
        ])
        for row in rows[1:]:
            for cell in row:
                self.assert_csv_text_safe(cell)

    def test_summary_csv_neutralizes_untrusted_text_and_keeps_numeric_cells(self) -> None:
        summary: dict[str, object] = {
            "ruleset_name": " +SUM(1,1)",
            "ruleset_version": "\t@v1",
            "input_file": "-leads.csv",
            "input_sheet": "\r=Sheet1",
            "input_sha256": "0" * 64,
            "ruleset_sha256": "1" * 64,
            "total_data_rows": 12,
            "rows_with_findings": 3,
            "clean_rows_no_findings": 9,
            "finding_count": 4,
            "finding_counts_by_code": {code: (4 if code == "EMAIL_SYNTAX" else 0) for code in q.RULE_ORDER},
            "severity_counts": {"high": 2, "medium": 1, "low": 1},
            "clean_definition": q.CLEAN_DEFINITION,
        }
        raw_csv = q._summary_to_csv_bytes(summary).decode("utf-8")
        rows = list(csv.reader(io.StringIO(raw_csv)))
        self.assertEqual(rows[0], ["metric", "value"])
        metrics = {row[0]: row[1] for row in rows[1:]}
        self.assertEqual(metrics["ruleset_name"], "' +SUM(1,1)")
        self.assertEqual(metrics["ruleset_version"], "'\t@v1")
        self.assertEqual(metrics["input_file"], "'-leads.csv")
        self.assertEqual(metrics["input_sheet"], "'\r=Sheet1")
        numeric_expected = {
            "total_data_rows": "12",
            "rows_with_findings": "3",
            "clean_rows_no_findings": "9",
            "finding_count": "4",
            "severity_high": "2",
            "severity_medium": "1",
            "severity_low": "1",
            "code_EMAIL_SYNTAX": "4",
            "code_EMAIL_DUPLICATE": "0",
            "code_PHONE_FORMAT_VARIANT": "0",
        }
        for key, expected in numeric_expected.items():
            with self.subTest(numeric=key):
                self.assertEqual(metrics[key], expected)
                self.assertNotIn("'", metrics[key])
        for row in rows[1:]:
            self.assert_csv_text_safe(row[1])
        # JSON serialization keeps the raw text; only summary.csv gets display prefixes.
        json_summary = json.loads(q._summary_to_json_bytes(summary).decode("utf-8"))
        self.assertEqual(json_summary, summary)
        self.assertEqual(json_summary["ruleset_name"], " +SUM(1,1)")

    def test_cli_exceptions_and_summary_csv_neutralized_while_json_keeps_raw(self) -> None:
        rules_payload = copy.deepcopy(DEFAULT_RULES_DICT)
        rules_payload.update(
            {
                "ruleset_name": "=EVIL()",
                "ruleset_version": "  @v1",
                "record_id_field": "=lead_id",
                "required_fields": ["=lead_id", "+company", "email", "phone"],
                "email_fields": ["email"],
                "conflict_fields": ["+company", "phone"],
                "phone_fields": [],
            }
        )
        rules_path = self.write_file("dangerous_rules.json", json.dumps(rules_payload, indent=2) + "\n")
        header = ["=lead_id", "+company", "email", "phone", "note"]
        rows = [
            header,
            ["=ID(1)", "=SUM(1;1)", "user.one@example.test", "@PHONE(1)", "synthetic"],
            ["=ID(1)", "-Alt", "two@example.test", "+1 555 010 0401", "synthetic"],
            ["+ID(2)", "+Alpha", "user.three@example.test", "-555", "synthetic"],
            ["+ID(2)", "+Beta", "user.four@example.test", "@PHONE(2)", "synthetic"],
            ["G-3", "   ", "user.five@example.test", "+1 555 010 0405", "synthetic"],
        ]
        input_path = self.write_file("dangerous_text.csv", table_text(rows))
        input_before = input_path.read_bytes()
        out_dir = self.tmp / "dangerous_out"
        completed = self.run_sample_or_paths(input_path, out_dir, rules_path=rules_path, workbook=out_dir / "findings.xlsx")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(input_path.read_bytes(), input_before)

        rules, rules_sha = q.load_rules(rules_path)
        findings = q.evaluate_table(q.load_table(input_path), rules)
        self.assertEqual(len(findings), 7)
        self.assertEqual({(finding.code, finding.severity) for finding in findings}, {
            ("RECORD_ID_DUPLICATE", "high"),
            ("FIELD_CONFLICT", "high"),
            ("REQUIRED_FIELD_MISSING", "high"),
        })
        out_rows = read_exceptions(out_dir / "exceptions.csv")
        self.assertEqual(len(out_rows), len(findings))
        for finding, row in zip(findings, out_rows):
            with self.subTest(code=finding.code, field=finding.field, rows=finding.row_numbers):
                self.assertEqual(row["code"], finding.code)
                self.assertEqual(row["severity"], finding.severity)
                self.assertEqual(row["record_id"], q.neutralize_csv_text(finding.record_id))
                self.assertEqual(row["row_numbers"], ";".join(map(str, finding.row_numbers)))
                self.assertEqual(row["field"], q.neutralize_csv_text(finding.field))
                self.assertEqual(row["raw_value"], q.neutralize_csv_text(finding.raw_value))
                self.assertEqual(row["message"], q.neutralize_csv_text(finding.message))
                for cell in row.values():
                    self.assert_csv_text_safe(cell)
        by_shape = {(row["code"], row["field"], row["raw_value"]) for row in out_rows}
        self.assertIn(("RECORD_ID_DUPLICATE", "'=lead_id", "'=ID(1)"), by_shape)
        self.assertIn(("RECORD_ID_DUPLICATE", "'=lead_id", "'+ID(2)"), by_shape)
        self.assertIn(("FIELD_CONFLICT", "'+company", "'=SUM(1;1) | -Alt"), by_shape)
        self.assertIn(("FIELD_CONFLICT", "'+company", "'+Alpha | +Beta"), by_shape)
        self.assertIn(("FIELD_CONFLICT", "phone", "'@PHONE(1) | +1 555 010 0401"), by_shape)
        self.assertIn(("FIELD_CONFLICT", "phone", "'-555 | @PHONE(2)"), by_shape)
        self.assertIn(("REQUIRED_FIELD_MISSING", "'+company", "   "), by_shape)
        id_rows = [row for row in out_rows if row["field"] == "'=lead_id" and row["raw_value"] == "'=ID(1)"]
        self.assertEqual(len(id_rows), 1)
        self.assertEqual(id_rows[0]["record_id"], "'=ID(1)")

        raw_summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(raw_summary["ruleset_name"], "=EVIL()")
        self.assertEqual(raw_summary["ruleset_version"], "  @v1")
        self.assertEqual(raw_summary["total_data_rows"], 5)
        self.assertEqual(raw_summary["rows_with_findings"], 5)
        self.assertEqual(raw_summary["clean_rows_no_findings"], 0)
        self.assertEqual(raw_summary["finding_count"], 7)
        self.assertEqual(raw_summary["severity_counts"], {"high": 7, "medium": 0, "low": 0})
        self.assertEqual(raw_summary["input_sha256"], hashlib.sha256(input_before).hexdigest())
        self.assertEqual(raw_summary["ruleset_sha256"], rules_sha)
        metrics = read_summary_csv(out_dir / "summary.csv")
        self.assertEqual(metrics["ruleset_name"], "'=EVIL()")
        self.assertEqual(metrics["ruleset_version"], "'  @v1")
        expected_numeric = {
            "total_data_rows": "5",
            "rows_with_findings": "5",
            "clean_rows_no_findings": "0",
            "finding_count": "7",
            "severity_high": "7",
            "severity_medium": "0",
            "severity_low": "0",
            "code_RECORD_ID_DUPLICATE": "2",
            "code_FIELD_CONFLICT": "4",
            "code_REQUIRED_FIELD_MISSING": "1",
            "code_EMAIL_SYNTAX": "0",
            "code_EMAIL_DUPLICATE": "0",
            "code_PHONE_FORMAT_VARIANT": "0",
        }
        for key, expected in expected_numeric.items():
            with self.subTest(numeric=key):
                self.assertEqual(metrics[key], expected)
                self.assertNotIn("'", metrics[key])
        for key, value in metrics.items():
            with self.subTest(metric=key):
                self.assert_csv_text_safe(value)

@unittest.skipUnless(__import__("importlib").util.find_spec("openpyxl") is not None, "openpyxl is optional")
class XlsxTests(LeadPreQABase):
    def build_workbook(self, path: Path) -> None:
        from openpyxl import Workbook

        workbook = Workbook()
        leads = workbook.active
        leads.title = "Leads"
        leads.append(HEADER)
        leads.append(["L-1", "Avery Linden", "Northwind Components", "avery@example.test", "+1 555 010 0200", "row two"])
        leads.append([])  # blank worksheet row 3
        leads.append(["L-2", "Marin Quill", "", "marin@example.test", "+1 555 010 0201", "row four"])
        leads.append(["L-3", "Tobin Marsh", "Cedar Finch Logistics", "  avery@Example.test  ", "+1 555 010 0202", "row five"])
        other = workbook.create_sheet("Other")
        other.append(["not_the_header", "value"])
        other.append(["x", "y"])
        workbook.save(path)

    def test_xlsx_input_sheet_selection_and_annotated_workbook(self) -> None:
        from openpyxl import load_workbook

        input_path = self.tmp / "leads_input.xlsx"
        self.build_workbook(input_path)
        input_before = input_path.read_bytes()
        out_dir = self.tmp / "xlsx_out"
        report_path = out_dir / "findings.xlsx"
        completed = self.run_sample_or_paths(input_path, out_dir, workbook=report_path, sheet="Leads")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(input_path.read_bytes(), input_before)

        rows = read_exceptions(out_dir / "exceptions.csv")
        self.assertEqual(
            [(r["code"], r["severity"], r["record_id"], r["row_numbers"], r["field"], r["raw_value"]) for r in rows],
            [
                ("EMAIL_DUPLICATE", "medium", "L-1 | L-3", "2;5", "email", "avery@example.test |   avery@Example.test  "),
                ("REQUIRED_FIELD_MISSING", "high", "L-2", "4", "company", ""),
            ],
        )
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["input_file"], "leads_input.xlsx")
        self.assertEqual(summary["input_sheet"], "Leads")
        self.assertEqual(summary["input_sha256"], hashlib.sha256(input_before).hexdigest())
        self.assertEqual(summary["total_data_rows"], 3)
        self.assertEqual(summary["rows_with_findings"], 3)
        self.assertEqual(summary["clean_rows_no_findings"], 0)
        self.assertEqual(summary["finding_count"], 2)

        report = load_workbook(report_path, data_only=False)
        self.assertEqual(report.sheetnames, ["Summary", "Exceptions", "Input_Review"])
        summary_sheet = report["Summary"]
        summary_values = {
            summary_sheet.cell(row=row_number, column=1).value: summary_sheet.cell(row=row_number, column=2).value
            for row_number in range(2, summary_sheet.max_row + 1)
        }
        self.assertEqual(summary_values["Rule set"], DEFAULT_RULES_DICT["ruleset_name"])
        self.assertEqual(summary_values["Input sheet"], "Leads")
        self.assertEqual(summary_values["Total findings"], 2)
        self.assertEqual(summary_values["Code: EMAIL_DUPLICATE"], 1)
        self.assertIn("does not mean verified", summary_values["What clean means"])

        exceptions_sheet = report["Exceptions"]
        self.assertEqual([cell.value for cell in exceptions_sheet[1]], list(q.EXCEPTION_COLUMNS))
        self.assertEqual(exceptions_sheet.max_row, 3)
        self.assertEqual(exceptions_sheet["A2"].value, "EMAIL_DUPLICATE")
        self.assertTrue(str(exceptions_sheet["A2"].fill.fgColor.rgb).endswith("FFEB9C"))
        self.assertEqual(exceptions_sheet["A3"].value, "REQUIRED_FIELD_MISSING")
        self.assertTrue(str(exceptions_sheet["A3"].fill.fgColor.rgb).endswith("FFC7CE"))
        self.assertEqual(exceptions_sheet.freeze_panes, "A2")
        self.assertEqual(exceptions_sheet.auto_filter.ref, "A1:G3")

        review = report["Input_Review"]
        review_headers = [cell.value for cell in review[1]]
        self.assertEqual(review_headers, ["source_row", *HEADER, "finding_count", "finding_codes", "finding_severities"])
        self.assertEqual([review.cell(row=r, column=1).value for r in (2, 3, 4)], [2, 4, 5])
        self.assertEqual(review.cell(row=2, column=2).value, "L-1")
        self.assertEqual(review.cell(row=2, column=5).value, "avery@example.test")
        self.assertEqual(review.cell(row=2, column=8).value, 1)
        self.assertEqual(review.cell(row=2, column=9).value, "EMAIL_DUPLICATE")
        self.assertEqual(review.cell(row=3, column=2).value, "L-2")
        # openpyxl reads an empty report cell back as None; the in-memory raw value is "".
        self.assertIsNone(review.cell(row=3, column=4).value)
        self.assertEqual(review.cell(row=3, column=9).value, "REQUIRED_FIELD_MISSING")
        self.assertEqual(review.cell(row=4, column=2).value, "L-3")
        self.assertEqual(review.cell(row=4, column=5).value, "  avery@Example.test  ")
        self.assertEqual(review.cell(row=4, column=9).value, "EMAIL_DUPLICATE")
        self.assertEqual(review.cell(row=4, column=7).value, "row five")
        self.assertEqual(review.freeze_panes, "A2")

    def test_xlsx_active_sheet_default_and_sheet_errors(self) -> None:
        input_path = self.tmp / "active_leads.xlsx"
        self.build_workbook(input_path)
        out_dir = self.tmp / "active_out"
        completed = self.run_sample_or_paths(input_path, out_dir)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["input_sheet"], "Leads")
        self.assertEqual(summary["finding_count"], 2)

        error_out = self.tmp / "sheet_error_out"
        completed = run_cli(
            "--input", rel(input_path),
            "--rules", rel(DEFAULT_RULES_PATH),
            "--out-dir", rel(error_out),
            "--sheet", "MissingSheet",
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Worksheet 'MissingSheet' was not found", completed.stderr)
        self.assertIn("Leads", completed.stderr)
        self.assertFalse(error_out.exists())

        completed = run_cli(
            "--input", rel(input_path),
            "--rules", rel(DEFAULT_RULES_PATH),
            "--out-dir", rel(error_out),
            "--sheet", "Other",
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Missing required column(s)", completed.stderr)
        self.assertFalse(error_out.exists())

    def test_corrupt_xlsx_fails_cleanly(self) -> None:
        bad = self.write_file("not_really.xlsx", "this is not a zip workbook")
        out_dir = self.tmp / "bad_xlsx_out"
        completed = run_cli("--input", rel(bad), "--rules", rel(DEFAULT_RULES_PATH), "--out-dir", rel(out_dir))
        self.assertEqual(completed.returncode, 2)
        self.assertIn("Could not open XLSX input", completed.stderr)
        self.assertFalse(out_dir.exists())

    def test_csv_neutralizes_formula_like_raw_while_workbook_stores_text(self) -> None:
        from openpyxl import load_workbook

        rows = [
            HEADER,
            ["F-1", "Avery Linden", "Northwind Components", "=1+1", "+1 555 010 0700", '=HYPERLINK("https://example.invalid")'],
        ]
        input_path = self.write_file("formula_like.csv", table_text(rows))
        out_dir = self.tmp / "formula_out"
        report_path = out_dir / "findings.xlsx"
        completed = self.run_sample_or_paths(input_path, out_dir, workbook=report_path)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows_out = read_exceptions(out_dir / "exceptions.csv")
        self.assertEqual([(r["code"], r["raw_value"]) for r in rows_out], [("EMAIL_SYNTAX", "'=1+1")])
        self.assertEqual(input_path.read_text(encoding="utf-8"), table_text(rows))
        report = load_workbook(report_path, data_only=False)
        raw_cell = report["Exceptions"]["F2"]
        self.assertEqual(raw_cell.value, "=1+1")
        self.assertEqual(raw_cell.data_type, "s")
        review_cell = report["Input_Review"]["G2"]
        self.assertEqual(review_cell.value, '=HYPERLINK("https://example.invalid")')
        self.assertEqual(review_cell.data_type, "s")
        formulas = [
            sheet.title
            for sheet in report.worksheets
            for row_cells in sheet.iter_rows()
            for cell in row_cells
            if cell.data_type == "f"
        ]
        self.assertEqual(formulas, [])

    def test_untrusted_headers_and_raw_data_are_literal_never_formula(self) -> None:
        import zipfile
        from openpyxl import load_workbook

        dangerous_headers = ["=1+1", "+2+2", "-3-3", "@SUM(A1:A2)", "\t=4+4", "\r=5+5"]
        data = [
            [
                "=1+1", "+Name", "=9+9", "@SUM(1,2)", "+2+2",
                '=HYPERLINK("https://example.invalid","demo")',
                "=2+3", "+3+4", "-5-6", "@SUM(B1:B2)", "\t=6+7", "\r=7+8",
            ],
            [
                "=1+1", "\t+TabName", "@Co", "\t=6+6", "-2-2",
                "@cmd|' /C calc'!A0",
                "=8+9", "+4+5", "-6-7", "@SUM(C1:C2)", "\t=7+8", "\r=7+8",
            ],
        ]
        headers = [*HEADER, *dangerous_headers]
        input_text = table_text([headers, *data])
        input_path = self.write_file("=leads+@-.csv", input_text)
        rules_path = self.write_rules(ruleset_name="=1+1", ruleset_version="@v1")
        out_dir = self.tmp / "literal_out"
        report_path = out_dir / "findings.xlsx"
        completed = self.run_sample_or_paths(input_path, out_dir, rules_path=rules_path, workbook=report_path)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(input_path.read_bytes(), input_text.encode("utf-8"))

        report = load_workbook(report_path, data_only=False)
        self.assertEqual(report.sheetnames, ["Summary", "Exceptions", "Input_Review"])
        wrong_types = [
            (sheet.title, cell.coordinate, cell.data_type, cell.value)
            for sheet in report.worksheets
            for row_cells in sheet.iter_rows()
            for cell in row_cells
            if cell.data_type in ("f", "e")
        ]
        self.assertEqual(wrong_types, [])

        summary = report["Summary"]
        for coordinate, expected in (("B2", "=1+1"), ("B3", "@v1"), ("B5", "=leads+@-.csv")):
            with self.subTest(sheet="Summary", coordinate=coordinate):
                self.assertEqual(summary[coordinate].value, expected)
                self.assertEqual(summary[coordinate].data_type, "s")
        self.assertEqual((summary["B8"].value, summary["B8"].data_type), (2, "n"))

        exceptions_sheet = report["Exceptions"]
        self.assertEqual([cell.value for cell in exceptions_sheet[1]], list(q.EXCEPTION_COLUMNS))
        for row_cells in exceptions_sheet.iter_rows(min_row=2):
            for cell in row_cells:
                self.assertEqual(cell.data_type, "s", cell.coordinate)
        self.assertEqual([exceptions_sheet.cell(row=r, column=3).value for r in range(2, 9)], ["=1+1"] * 7)
        self.assertEqual(
            [exceptions_sheet.cell(row=r, column=6).value for r in range(2, 9)],
            [
                "=1+1",
                "=9+9 | @Co",
                "@SUM(1,2) | \t=6+6",
                "@SUM(1,2)",
                "+2+2 | -2-2",
                "+2+2 | -2-2",
                "\t=6+6",
            ],
        )
        self.assertTrue(exceptions_sheet["G2"].value.startswith("Record ID '=1+1' appears on 2 rows"))
        self.assertEqual(exceptions_sheet["F8"].value, "\t=6+6")
        self.assertEqual(exceptions_sheet["G8"].data_type, "s")

        # The human-review CSV keeps its display neutralization while the workbook keeps raw strings.
        self.assertEqual(
            [(r["code"], r["field"], r["raw_value"]) for r in read_exceptions(out_dir / "exceptions.csv")],
            [
                ("RECORD_ID_DUPLICATE", "record_id", "'=1+1"),
                ("FIELD_CONFLICT", "company", "'=9+9 | @Co"),
                ("FIELD_CONFLICT", "email", "'@SUM(1,2) | \t=6+6"),
                ("EMAIL_SYNTAX", "email", "'@SUM(1,2)"),
                ("FIELD_CONFLICT", "phone", "'+2+2 | -2-2"),
                ("PHONE_FORMAT_VARIANT", "phone", "'+2+2 | -2-2"),
                ("EMAIL_SYNTAX", "email", "'\t=6+6"),
            ],
        )

        review = report["Input_Review"]
        expected_review_headers = [
            "source_row",
            *HEADER,
            "=1+1",
            "+2+2",
            "-3-3",
            "@SUM(A1:A2)",
            "=4+4",
            "=5+5",
            "finding_count",
            "finding_codes",
            "finding_severities",
        ]
        self.assertEqual([cell.value for cell in review[1]], expected_review_headers)
        for row_index, expected_row in enumerate(data, start=2):
            self.assertEqual(review.cell(row=row_index, column=1).value, row_index)
            for column_index, expected in enumerate(expected_row, start=2):
                cell = review.cell(row=row_index, column=column_index)
                with self.subTest(cell=cell.coordinate):
                    self.assertEqual(cell.value, expected)
                    self.assertEqual(cell.data_type, "s")
        self.assertEqual(review["N2"].value, 6)
        self.assertEqual(review["O2"].value, "RECORD_ID_DUPLICATE;FIELD_CONFLICT;EMAIL_SYNTAX;PHONE_FORMAT_VARIANT")
        self.assertEqual(review["P2"].value, "high;medium;low")
        self.assertEqual(review["N3"].value, 6)
        self.assertEqual(review["O3"].value, "RECORD_ID_DUPLICATE;FIELD_CONFLICT;PHONE_FORMAT_VARIANT;EMAIL_SYNTAX")
        self.assertEqual(review["P3"].value, "high;low;medium")

        with zipfile.ZipFile(report_path) as archive:
            sheet_xml_names = sorted(
                name for name in archive.namelist()
                if name.startswith("xl/worksheets/") and name.endswith(".xml")
            )
            self.assertEqual(len(sheet_xml_names), 3)
            for name in sheet_xml_names:
                with self.subTest(xml=name):
                    xml_text = archive.read(name).decode("utf-8")
                    self.assertIn("<sheetData", xml_text)
                    self.assertNotRegex(xml_text, r"<f(?:\s[^>]*)?/?>")
                    self.assertNotIn("<f>", xml_text)

    def test_invalid_xml_control_characters_fail_cleanly_without_outputs(self) -> None:
        safe_row = ["L-1", "Avery Linden", "Northwind Components", "avery@example.test", "+1 555 010 0700", "ordinary note"]
        cases: list[tuple[str, list[str], list[list[str]], dict[str, object], str]] = [
            (
                "header_control",
                [*HEADER[:-1], "bad\x0bheader"],
                [safe_row],
                {},
                "(worksheet 'Input_Review', cell G1)",
            ),
            (
                "data_control",
                HEADER,
                [[*safe_row[:-1], "bad\x0bnote"]],
                {},
                "(worksheet 'Input_Review', cell G2)",
            ),
            (
                "exceptions_derived_text_control",
                HEADER,
                [[*safe_row[:3], "bad\x0bemail", *safe_row[4:]]],
                {},
                "(worksheet 'Exceptions', cell F2)",
            ),
            (
                "rules_metadata_control",
                HEADER,
                [safe_row],
                {"ruleset_name": "bad\x0bname"},
                "(worksheet 'Summary', cell B2)",
            ),
        ]
        for name, header_row, data_rows, rule_changes, expected_location in cases:
            with self.subTest(case=name):
                input_path = self.write_file(f"{name}.csv", table_text([header_row, *data_rows]))
                rules_path = self.write_rules(f"{name}_rules.json", **rule_changes)
                out_dir = self.tmp / f"{name}_out"
                report_path = out_dir / "findings.xlsx"
                completed = self.run_sample_or_paths(input_path, out_dir, rules_path=rules_path, workbook=report_path)
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertEqual(completed.stdout, "")
                self.assertNotIn("Traceback", completed.stderr)
                self.assertNotIn("IllegalCharacterError", completed.stderr)
                self.assertIn("error: Workbook export cannot store invalid XML control characters", completed.stderr)
                self.assertIn(expected_location, completed.stderr)
                self.assertFalse(out_dir.exists())
                self.assertFalse(report_path.exists())

    def test_workbook_text_longer_than_excel_limit_fails_cleanly(self) -> None:
        safe_row = ["L-1", "Avery Linden", "Northwind Components", "avery@example.test", "+1 555 010 0700", "x" * 32768]
        input_path = self.write_file("oversized_note.csv", table_text([HEADER, safe_row]))
        out_dir = self.tmp / "oversized_out"
        report_path = out_dir / "findings.xlsx"
        completed = self.run_sample_or_paths(input_path, out_dir, workbook=report_path)
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertEqual(completed.stdout, "")
        self.assertNotIn("Traceback", completed.stderr)
        self.assertIn(
            "error: Workbook export cannot store text longer than 32767 characters "
            "(worksheet 'Input_Review', cell G2).",
            completed.stderr,
        )
        self.assertFalse(out_dir.exists())
        self.assertFalse(report_path.exists())
class StaticAndDocsTests(LeadPreQABase):
    def test_implementation_imports_no_network_or_process_modules(self) -> None:
        source = (ROOT / "lead_preqa.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported_roots: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_roots.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.split(".")[0])
        allowed = {
            "__future__", "argparse", "csv", "hashlib", "io", "json", "re", "sys",
            "unicodedata", "zipfile", "dataclasses", "datetime", "pathlib", "typing", "openpyxl",
        }
        forbidden = {
            "socket", "ssl", "urllib", "urllib3", "http", "requests", "httpx", "aiohttp",
            "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc", "asyncio",
            "subprocess", "webbrowser", "paramiko", "pycurl", "websocket", "websockets",
        }
        self.assertEqual(imported_roots & forbidden, set())
        self.assertTrue(imported_roots <= allowed, f"Unexpected import roots: {sorted(imported_roots - allowed)}")
        self.assertNotIn("http://", source.lower())
        self.assertNotIn("https://", source.lower())
        self.assertNotIn("socket.", source)
        self.assertNotIn("subprocess", source)

    def test_code_and_readme_have_no_absolute_machine_paths(self) -> None:
        texts = {
            "lead_preqa.py": (ROOT / "lead_preqa.py").read_text(encoding="utf-8"),
            "README.md": (ROOT / "README.md").read_text(encoding="utf-8"),
        }
        absolute_patterns = [
            r"\b[A-Za-z]:[\\/]",
            r"\\\\[A-Za-z0-9_.-]+\\",
            r"/Users/[^/\s]+",
            r"/home/[^/\s]+",
            re.escape(str(ROOT)),
        ]
        for name, text in texts.items():
            for pattern in absolute_patterns:
                with self.subTest(file=name, pattern=pattern):
                    self.assertIsNone(re.search(pattern, text))

    def test_readme_has_required_sections_disclaimers_and_command_names(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        required_phrases = [
            "What this is",
            "What it does NOT do",
            "Quickstart",
            "Synthetic inputs, rules, and outputs",
            "Finding code table",
            'What "clean" means',
            "Limitations",
            "Privacy note",
            "python lead_preqa.py --input sample_data/clean_leads.csv --rules sample_data/rules.json --out-dir outputs/clean --workbook outputs/clean/findings.xlsx",
            "python lead_preqa.py --input sample_data/demo_leads.csv --rules sample_data/rules.json --out-dir outputs/demo --workbook outputs/demo/findings.xlsx",
            "python -m unittest discover -s tests -v",
            "not legal advice",
            "not a compliance certification",
            "not verified",
            "not been visually inspected",
            "USD 75-125",
            "no revenue",
        ]
        for phrase in required_phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, readme)
        for code in q.RULE_ORDER:
            with self.subTest(code=code):
                self.assertIn(code, readme)
        for filename in ("exceptions.csv", "summary.json", "summary.csv", "findings.xlsx", "test_run.txt", "sample_run.txt"):
            with self.subTest(filename=filename):
                self.assertIn(filename, readme)


if __name__ == "__main__":
    unittest.main(verbosity=2)
