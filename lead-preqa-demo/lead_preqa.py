#!/usr/bin/env python3
"""Deterministic pre-delivery QA for a spreadsheet of manually pre-approved leads.

This is a synthetic technical portfolio sample. It performs local, conservative
internal checks only. It does not use the network, enrich records, score leads,
verify mailbox deliverability, approve rows, or modify the input workbook/file.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

RULE_ORDER: tuple[str, ...] = (
    "RECORD_ID_DUPLICATE",
    "FIELD_CONFLICT",
    "REQUIRED_FIELD_MISSING",
    "EMAIL_SYNTAX",
    "EMAIL_DUPLICATE",
    "PHONE_FORMAT_VARIANT",
)
SEVERITIES: tuple[str, ...] = ("high", "medium", "low")
EXCEPTION_COLUMNS: tuple[str, ...] = (
    "code",
    "severity",
    "record_id",
    "row_numbers",
    "field",
    "raw_value",
    "message",
)
CLEAN_DEFINITION: str = (
    "clean_rows_no_findings counts rows with zero findings under this ruleset only; "
    "it does not mean verified, contactable, deliverable, approved, or compliant."
)
_RULE_KEYS = {
    "ruleset_name",
    "ruleset_version",
    "record_id_field",
    "required_fields",
    "email_fields",
    "conflict_fields",
    "phone_fields",
    "severities",
}
_WHITESPACE_RE = re.compile(r"\s+")
_LOCAL_PART_RE = re.compile(
    r"[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+"
    r"(?:\.[A-Za-z0-9!#$%&'*+/=?^_\x60{|}~-]+)*"
)
_DOMAIN_LABEL_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_TLD_RE = re.compile(r"[A-Za-z]{2,63}")
_CORE_DATE_RE = re.compile(
    rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:(?:created|modified)>)"
)
_EXCEL_FIXED_DT = datetime(2000, 1, 1, 0, 0, 0)
_EXCEL_CELL_MAX_CHARS = 32767
# XML 1.0 forbids these controls (tab, LF, and CR are allowed), surrogates, and the two noncharacters.
_XML_ILLEGAL_TEXT_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


class LeadPreQAError(Exception):
    """Base class for controlled input, rules, and output errors."""


class RulesError(LeadPreQAError):
    """The rules JSON is missing, unreadable, or invalid."""


class InputError(LeadPreQAError):
    """The lead input is missing, unreadable, ambiguous, or structurally invalid."""


class OutputError(LeadPreQAError):
    """An output cannot be built or safely written."""


@dataclass(frozen=True)
class Rules:
    ruleset_name: str
    ruleset_version: str
    record_id_field: str
    required_fields: tuple[str, ...]
    email_fields: tuple[str, ...]
    conflict_fields: tuple[str, ...]
    phone_fields: tuple[str, ...]
    severities: dict[str, str]


@dataclass(frozen=True)
class SourceRow:
    row_number: int
    values: dict[str, str]


@dataclass(frozen=True)
class DataTable:
    headers: tuple[str, ...]
    rows: tuple[SourceRow, ...]
    sheet_name: str | None = None


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    record_id: str
    row_numbers: tuple[int, ...]
    field: str
    raw_value: str
    message: str


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_text(value: str) -> str:
    """Comparison-only normalization: NFKC, trim, collapse whitespace runs.

    Case, punctuation, and accents are preserved. Callers keep raw cell text
    untouched in SourceRow.values and reports.
    """
    text = unicodedata.normalize("NFKC", value)
    return _WHITESPACE_RE.sub(" ", text.strip())


def has_acceptable_email_syntax(value: str) -> bool:
    """Narrow ASCII dot-atom screen; not an RFC validity verdict.

    The value is normalized with normalize_text first. Quoted local parts,
    internationalized addresses, and unusual-but-legal forms are intentionally
    left for human review rather than declared invalid.
    """
    text = normalize_text(value)
    if not text or len(text) > 254 or text.count("@") != 1:
        return False
    local, domain = text.split("@")
    if not 1 <= len(local) <= 64 or _LOCAL_PART_RE.fullmatch(local) is None:
        return False
    if len(domain) > 253:
        return False
    labels = domain.split(".")
    if len(labels) < 2:
        return False
    if any(_DOMAIN_LABEL_RE.fullmatch(label) is None for label in labels):
        return False
    return _TLD_RE.fullmatch(labels[-1]) is not None


def email_comparison_key(value: str) -> str | None:
    """Return the duplicate/comparison key for a single-@ email, else None.

    Local-part case is deliberately preserved. Domain case is ignored and
    outer whitespace is removed via normalize_text. No local-part lowercasing
    or fuzzy matching is performed.
    """
    text = normalize_text(value)
    if text.count("@") != 1:
        return None
    local, domain = text.split("@")
    if not local or not domain:
        return None
    return local + "@" + domain.lower()


def _string_list(obj: dict[str, Any], key: str, *, allow_empty: bool) -> tuple[str, ...]:
    value = obj[key]
    if not isinstance(value, list):
        raise RulesError(f"Rules key '{key}' must be a JSON array of strings.")
    if not allow_empty and not value:
        raise RulesError(f"Rules key '{key}' must not be empty.")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise RulesError(f"Rules key '{key}' must contain only non-empty strings.")
    if len(set(value)) != len(value):
        raise RulesError(f"Rules key '{key}' contains duplicate field names.")
    return tuple(value)


def validate_rules_object(obj: Any) -> Rules:
    if not isinstance(obj, dict):
        raise RulesError("Rules JSON must be a JSON object.")
    keys = set(obj)
    missing = sorted(_RULE_KEYS - keys)
    unknown = sorted(keys - _RULE_KEYS)
    if missing:
        raise RulesError("Rules JSON is missing key(s): " + ", ".join(missing))
    if unknown:
        raise RulesError("Rules JSON has unknown key(s): " + ", ".join(unknown))
    for key in ("ruleset_name", "ruleset_version", "record_id_field"):
        if not isinstance(obj[key], str) or not obj[key].strip():
            raise RulesError(f"Rules key '{key}' must be a non-empty string.")
    required_fields = _string_list(obj, "required_fields", allow_empty=False)
    email_fields = _string_list(obj, "email_fields", allow_empty=True)
    conflict_fields = _string_list(obj, "conflict_fields", allow_empty=True)
    phone_fields = _string_list(obj, "phone_fields", allow_empty=True)
    record_id_field = obj["record_id_field"]
    if record_id_field not in required_fields:
        raise RulesError("record_id_field must be included in required_fields.")
    severities_obj = obj["severities"]
    if not isinstance(severities_obj, dict):
        raise RulesError("Rules key 'severities' must be a JSON object.")
    if set(severities_obj) != set(RULE_ORDER):
        missing_codes = sorted(set(RULE_ORDER) - set(severities_obj))
        unknown_codes = sorted(set(severities_obj) - set(RULE_ORDER))
        details = []
        if missing_codes:
            details.append("missing " + ", ".join(missing_codes))
        if unknown_codes:
            details.append("unknown " + ", ".join(unknown_codes))
        raise RulesError("Rules 'severities' must cover exactly the supported codes (" + "; ".join(details) + ").")
    severities: dict[str, str] = {}
    for code in RULE_ORDER:
        severity = severities_obj[code]
        if severity not in SEVERITIES:
            raise RulesError(f"Severity for {code} must be one of high, medium, low.")
        severities[code] = severity
    return Rules(
        ruleset_name=obj["ruleset_name"],
        ruleset_version=obj["ruleset_version"],
        record_id_field=record_id_field,
        required_fields=required_fields,
        email_fields=email_fields,
        conflict_fields=conflict_fields,
        phone_fields=phone_fields,
        severities=severities,
    )


def load_rules(path: str | Path) -> tuple[Rules, str]:
    rules_path = Path(path)
    try:
        raw = rules_path.read_bytes()
    except OSError as exc:
        raise RulesError(f"Rules file not found or unreadable: {rules_path}") from exc
    try:
        obj = json.loads(raw.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise RulesError("Rules file is not valid UTF-8 JSON.") from exc
    except json.JSONDecodeError as exc:
        raise RulesError(f"Rules file is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno}).") from exc
    return validate_rules_object(obj), sha256_bytes(raw)


def _prepare_headers(header_cells: Sequence[str]) -> tuple[str, ...]:
    if not header_cells or all(normalize_text(str(cell)) == "" for cell in header_cells):
        raise InputError("Header row is empty; expected column names in row 1.")
    headers: list[str] = []
    for index, cell in enumerate(header_cells, start=1):
        name = str(cell).strip()
        if not name:
            raise InputError(f"Header row has an empty column name at position {index}.")
        headers.append(name)
    seen: set[str] = set()
    duplicates: list[str] = []
    for name in headers:
        if name in seen and name not in duplicates:
            duplicates.append(name)
        seen.add(name)
    if duplicates:
        raise InputError("Header row contains duplicate column name(s): " + ", ".join(duplicates))
    return tuple(headers)


def _build_table(
    header_cells: Sequence[str],
    numbered_rows: Iterable[tuple[int, Sequence[str]]],
    *,
    sheet_name: str | None,
) -> DataTable:
    headers = _prepare_headers(header_cells)
    rows: list[SourceRow] = []
    for row_number, cells_seq in numbered_rows:
        cells = [str(cell) for cell in cells_seq]
        if not any(normalize_text(cell) for cell in cells):
            continue  # Blank rows are skipped, but their row numbers remain consumed.
        if len(cells) > len(headers):
            extras = cells[len(headers):]
            if any(normalize_text(cell) for cell in extras):
                raise InputError(
                    f"Row {row_number} has more non-empty cells ({len(cells)}) than header columns ({len(headers)})."
                )
            cells = cells[: len(headers)]
        padded = cells + [""] * (len(headers) - len(cells))
        rows.append(SourceRow(row_number=row_number, values=dict(zip(headers, padded))))
    if not rows:
        raise InputError("Input has a header row but no non-empty data rows to check.")
    return DataTable(headers=headers, rows=tuple(rows), sheet_name=sheet_name)


def _read_delimited(path: Path, delimiter: str) -> DataTable:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputError(f"Input file not found or unreadable: {path}") from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError("Input is not valid UTF-8 text (an optional UTF-8 BOM is allowed).") from exc
    if not text.strip():
        raise InputError("Input file is empty; expected a header row and at least one data row.")
    try:
        with io.StringIO(text, newline="") as handle:
            records = list(
                csv.reader(
                    handle,
                    delimiter=delimiter,
                    quotechar='"',
                    doublequote=True,
                    strict=True,
                )
            )
    except csv.Error as exc:
        raise InputError(f"Could not parse delimited input as CSV/TSV: {exc}") from exc
    if not records:
        raise InputError("Input file is empty; expected a header row and at least one data row.")
    header_cells = records[0]
    numbered_rows = [(record_number, record) for record_number, record in enumerate(records[1:], start=2)]
    return _build_table(header_cells, numbered_rows, sheet_name=None)


def _cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (int, float)):
        return str(value)
    return str(value)


def _read_xlsx(path: Path, sheet_name: str | None) -> DataTable:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise InputError("XLSX input requires the optional 'openpyxl' package (tested with 3.1.5).") from exc
    try:
        workbook = load_workbook(filename=str(path), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several exception types for corrupt workbooks.
        raise InputError(f"Could not open XLSX input: {exc}") from exc
    try:
        if sheet_name is not None:
            if sheet_name not in workbook.sheetnames:
                raise InputError(
                    f"Worksheet '{sheet_name}' was not found. Available sheets: " + ", ".join(workbook.sheetnames)
                )
            worksheet = workbook[sheet_name]
        else:
            worksheet = workbook.active
            if worksheet is None:
                raise InputError("XLSX workbook has no active worksheet.")
        actual_sheet = worksheet.title
        try:
            row_iterator = worksheet.iter_rows(min_row=1, values_only=True)
            header_values = next(row_iterator)
        except StopIteration as exc:
            raise InputError("Worksheet is empty; expected a header row and at least one data row.") from exc
        header_cells = [_cell_to_text(value) for value in header_values]
        numbered_rows = [
            (row_number, [_cell_to_text(value) for value in row_values])
            for row_number, row_values in enumerate(row_iterator, start=2)
        ]
        return _build_table(header_cells, numbered_rows, sheet_name=actual_sheet)
    finally:
        try:
            workbook.close()
        except Exception:
            pass


def load_table(path: str | Path, sheet_name: str | None = None) -> DataTable:
    input_path = Path(path)
    if not input_path.is_file():
        raise InputError(f"Input file not found: {input_path}")
    suffix = input_path.suffix.lower()
    if suffix == ".csv":
        if sheet_name is not None:
            raise InputError("--sheet is only valid for .xlsx inputs.")
        return _read_delimited(input_path, ",")
    if suffix == ".tsv":
        if sheet_name is not None:
            raise InputError("--sheet is only valid for .xlsx inputs.")
        return _read_delimited(input_path, "\t")
    if suffix == ".xlsx":
        return _read_xlsx(input_path, sheet_name)
    raise InputError(f"Unsupported input extension '{input_path.suffix or '(none)'}'. Use .csv, .tsv, or .xlsx.")


def validate_columns(table: DataTable, rules: Rules) -> None:
    referenced: list[str] = []
    for field in (
        rules.record_id_field,
        *rules.required_fields,
        *rules.email_fields,
        *rules.conflict_fields,
        *rules.phone_fields,
    ):
        if field not in referenced:
            referenced.append(field)
    missing = [field for field in referenced if field not in table.headers]
    if missing:
        raise InputError("Missing required column(s) in input header: " + ", ".join(missing))


def _unique_strings(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _pipe_join_unique(values: Iterable[str]) -> str:
    return " | ".join(_unique_strings(values))


def _record_id_label(rows: Sequence[SourceRow], rules: Rules) -> str:
    ids = _unique_strings(
        normalized
        for row in rows
        if (normalized := normalize_text(row.values[rules.record_id_field])) != ""
    )
    return " | ".join(ids)


def evaluate_table(table: DataTable, rules: Rules) -> list[Finding]:
    """Apply the configured ruleset and return findings in stable order."""
    validate_columns(table, rules)
    rows = list(table.rows)
    field_index = {name: index for index, name in enumerate(table.headers)}
    rule_index = {code: index for index, code in enumerate(RULE_ORDER)}
    findings: list[Finding] = []

    def add(code: str, affected: Sequence[SourceRow], field: str, raw_value: str, message: str) -> None:
        ordered_rows = sorted(affected, key=lambda row: row.row_number)
        findings.append(
            Finding(
                code=code,
                severity=rules.severities[code],
                record_id=_record_id_label(ordered_rows, rules),
                row_numbers=tuple(row.row_number for row in ordered_rows),
                field=field,
                raw_value=raw_value,
                message=message,
            )
        )

    # 1. Required fields: empty after comparison normalization.
    for row in rows:
        for field in rules.required_fields:
            raw = row.values[field]
            if normalize_text(raw) == "":
                add(
                    "REQUIRED_FIELD_MISSING",
                    [row],
                    field,
                    raw,
                    f"Required field '{field}' is empty after whitespace normalization.",
                )

    # 2. Email syntax: non-empty values outside the narrow ASCII screen.
    # Empty emails are reported once as REQUIRED_FIELD_MISSING when required.
    for row in rows:
        for field in rules.email_fields:
            raw = row.values[field]
            if normalize_text(raw) and not has_acceptable_email_syntax(raw):
                add(
                    "EMAIL_SYNTAX",
                    [row],
                    field,
                    raw,
                    f"Non-empty value for '{field}' is outside the narrow ASCII email syntax pattern; "
                    "this is a review flag, not a deliverability or RFC-validity verdict.",
                )

    # Build record-ID groups once for duplicate-ID and same-ID conflict checks.
    id_groups: dict[str, list[SourceRow]] = {}
    for row in rows:
        id_key = normalize_text(row.values[rules.record_id_field])
        if id_key:
            id_groups.setdefault(id_key, []).append(row)

    # 3. Exact record-ID duplicate after documented normalization (case-sensitive).
    for id_key, group in id_groups.items():
        if len(group) > 1:
            add(
                "RECORD_ID_DUPLICATE",
                group,
                rules.record_id_field,
                _pipe_join_unique(row.values[rules.record_id_field] for row in group),
                f"Record ID '{id_key}' appears on {len(group)} rows; IDs are compared case-sensitively "
                "after NFKC and whitespace normalization, with no fuzzy matching.",
            )

    # 4. Conflicting non-empty values inside the same non-empty record-ID group.
    email_field_set = set(rules.email_fields)
    for id_key, group in id_groups.items():
        for field in rules.conflict_fields:
            entries: list[tuple[SourceRow, str]] = []
            for row in group:
                raw = row.values[field]
                if normalize_text(raw) == "":
                    continue
                key = email_comparison_key(raw) if field in email_field_set else None
                entries.append((row, key if key is not None else normalize_text(raw)))
            distinct_keys = _unique_strings(key for _, key in entries)
            if len(distinct_keys) > 1:
                add(
                    "FIELD_CONFLICT",
                    [row for row, _ in entries],
                    field,
                    _pipe_join_unique(row.values[field] for row, _ in entries),
                    f"Same record_id '{id_key}' has {len(distinct_keys)} distinct non-empty normalized values "
                    f"for '{field}'; no value was chosen or corrected.",
                )

    # 5. Duplicate normalized email addresses within each configured email field.
    for field in rules.email_fields:
        email_groups: dict[str, list[SourceRow]] = {}
        for row in rows:
            key = email_comparison_key(row.values[field])
            if key is not None:
                email_groups.setdefault(key, []).append(row)
        for key, group in email_groups.items():
            if len(group) > 1:
                add(
                    "EMAIL_DUPLICATE",
                    group,
                    field,
                    _pipe_join_unique(row.values[field] for row in group),
                    f"Same normalized email key '{key}' appears on {len(group)} rows in '{field}'. "
                    "Local-part case was preserved; domain case and outer whitespace were ignored for the key.",
                )

    # 6. Low-severity phone formatting note: same digits, different surface formats.
    for field in rules.phone_fields:
        digit_groups: dict[str, list[SourceRow]] = {}
        for row in rows:
            normalized = normalize_text(row.values[field])
            digits = "".join(char for char in normalized if "0" <= char <= "9")
            if digits:
                digit_groups.setdefault(digits, []).append(row)
        for digits, group in digit_groups.items():
            if len(group) < 2:
                continue
            surface_forms = _unique_strings(normalize_text(row.values[field]) for row in group)
            if len(surface_forms) > 1:
                add(
                    "PHONE_FORMAT_VARIANT",
                    group,
                    field,
                    _pipe_join_unique(row.values[field] for row in group),
                    f"Same digit sequence for '{field}' appears in {len(surface_forms)} different surface "
                    "formats across rows; formatting note only, not a phone-number validity check.",
                )

    findings.sort(
        key=lambda finding: (
            finding.row_numbers[0],
            field_index[finding.field],
            rule_index[finding.code],
            finding.row_numbers,
            finding.raw_value,
        )
    )
    return findings


def build_report(
    table: DataTable,
    rules: Rules,
    *,
    input_name: str,
    input_sha256: str,
    ruleset_sha256: str,
) -> dict[str, Any]:
    findings = evaluate_table(table, rules)
    finding_counts = {code: 0 for code in RULE_ORDER}
    severity_counts = {severity: 0 for severity in SEVERITIES}
    affected_rows: set[int] = set()
    for finding in findings:
        finding_counts[finding.code] += 1
        severity_counts[finding.severity] += 1
        affected_rows.update(finding.row_numbers)
    total_rows = len(table.rows)
    summary = {
        "ruleset_name": rules.ruleset_name,
        "ruleset_version": rules.ruleset_version,
        "input_file": input_name,
        "input_sheet": table.sheet_name,
        "input_sha256": input_sha256,
        "ruleset_sha256": ruleset_sha256,
        "total_data_rows": total_rows,
        "rows_with_findings": len(affected_rows),
        "clean_rows_no_findings": total_rows - len(affected_rows),
        "finding_count": len(findings),
        "finding_counts_by_code": finding_counts,
        "severity_counts": severity_counts,
        "clean_definition": CLEAN_DEFINITION,
    }
    return {
        "summary": summary,
        "findings": findings,
        "headers": table.headers,
        "rows": table.rows,
    }


def _summary_to_json_bytes(summary: dict[str, Any]) -> bytes:
    return (json.dumps(summary, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def neutralize_csv_text(value: str) -> str:
    """Prefix risky human-review CSV text with an apostrophe; never changes the source.

    A spreadsheet can treat a cell as a formula when its first interpreted
    character is =, +, -, or @, including after some leading whitespace. Leading
    tab/CR/LF/FF/VT are also neutralized because spreadsheet importers may trim
    or split on them. Only the CSV display text changes: summary.json and the
    in-memory report keep the original strings, and numeric metric cells are
    never passed through this function.
    """
    if not isinstance(value, str):
        raise TypeError("neutralize_csv_text expects a string")
    for char in value:
        if char.isspace():
            if char in "\t\r\n\f\v":
                return "'" + value
            continue
        return "'" + value if char in "=+-@" else value
    # All-whitespace text: prefix only if it contains a line-break/control whitespace.
    return "'" + value if any(char in "\t\r\n\f\v" for char in value) else value


def _exceptions_to_csv_bytes(findings: Sequence[Finding]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(EXCEPTION_COLUMNS)
    for finding in findings:
        cells = [
            finding.code,
            finding.severity,
            finding.record_id,
            ";".join(str(number) for number in finding.row_numbers),
            finding.field,
            finding.raw_value,
            finding.message,
        ]
        writer.writerow([neutralize_csv_text(str(cell)) for cell in cells])
    return buffer.getvalue().encode("utf-8")


def _summary_to_csv_bytes(summary: dict[str, Any]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["metric", "value"])
    scalar_keys = (
        "ruleset_name",
        "ruleset_version",
        "input_file",
        "input_sheet",
        "input_sha256",
        "ruleset_sha256",
        "total_data_rows",
        "rows_with_findings",
        "clean_rows_no_findings",
        "finding_count",
    )
    for key in scalar_keys:
        value = summary[key]
        if value is None:
            cell: Any = ""
        elif isinstance(value, str):
            cell = neutralize_csv_text(value)
        else:
            # Counts are JSON integers; write them as numbers, never as prefixed text.
            cell = value
        writer.writerow([key, cell])
    for severity in SEVERITIES:
        writer.writerow([f"severity_{severity}", summary["severity_counts"][severity]])
    for code in RULE_ORDER:
        writer.writerow([f"code_{code}", summary["finding_counts_by_code"][code]])
    return buffer.getvalue().encode("utf-8")


def _stabilize_xlsx(raw: bytes) -> bytes:
    """Rewrite the XLSX zip with fixed entry timestamps and fixed core dates."""
    source = io.BytesIO(raw)
    target = io.BytesIO()
    with zipfile.ZipFile(source, "r") as zin, zipfile.ZipFile(target, "w") as zout:
        for name in sorted(zin.namelist()):
            payload = zin.read(name)
            if name == "docProps/core.xml":
                payload = _CORE_DATE_RE.sub(rb"\g<1>2000-01-01T00:00:00Z\g<2>", payload)
            info = zipfile.ZipInfo(filename=name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            zout.writestr(info, payload)
    return target.getvalue()


def _build_workbook_bytes(report: dict[str, Any]) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        from openpyxl.utils.exceptions import IllegalCharacterError
    except ImportError as exc:
        raise OutputError("Workbook export requires the optional 'openpyxl' package (tested with 3.1.5).") from exc

    summary = report["summary"]
    findings: Sequence[Finding] = report["findings"]
    headers: tuple[str, ...] = report["headers"]
    rows: Sequence[SourceRow] = report["rows"]

    workbook = Workbook()
    workbook.properties.creator = "Tideweaver Studio synthetic QA sample"
    workbook.properties.lastModifiedBy = "Tideweaver Studio synthetic QA sample"
    workbook.properties.title = f"Lead pre-delivery QA report - {summary['ruleset_name']}"
    workbook.properties.created = _EXCEL_FIXED_DT
    workbook.properties.modified = _EXCEL_FIXED_DT

    header_fill = PatternFill("solid", fgColor="1F4E78")
    header_font = Font(bold=True, color="FFFFFF")
    severity_fills = {
        "high": PatternFill("solid", fgColor="FFC7CE"),
        "medium": PatternFill("solid", fgColor="FFEB9C"),
        "low": PatternFill("solid", fgColor="DDEBF7"),
    }
    severity_rank = {"high": 0, "medium": 1, "low": 2}

    def style_header(worksheet: Any) -> None:
        for cell in worksheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        worksheet.freeze_panes = "A2"

    def set_text(
        worksheet: Any,
        row_number: int,
        column_number: int,
        value: str,
        *,
        horizontal: str | None = None,
    ) -> Any:
        """Write one literal string cell: never a formula, error value, or number."""
        cell = worksheet.cell(row=row_number, column=column_number)
        location = f"worksheet '{worksheet.title}', cell {cell.coordinate}"
        if len(value) > _EXCEL_CELL_MAX_CHARS:
            raise InputError(
                f"Workbook export cannot store text longer than {_EXCEL_CELL_MAX_CHARS} characters "
                f"({location}). Shorten the input or rules text, or omit --workbook."
            )
        if _XML_ILLEGAL_TEXT_RE.search(value):
            raise InputError(
                f"Workbook export cannot store invalid XML control characters ({location}). "
                "Remove them from the input or rules text, or omit --workbook."
            )
        try:
            cell.value = value
        except IllegalCharacterError as exc:  # Defense in depth if openpyxl changes its character checks.
            raise InputError(
                f"Workbook export cannot store invalid XML control characters ({location}). "
                "Remove them from the input or rules text, or omit --workbook."
            ) from exc
        # openpyxl guesses "=" strings as formulas during assignment; force literal text afterward.
        cell.data_type = "s"
        cell.alignment = Alignment(vertical="top", horizontal=horizontal, wrap_text=True)
        return cell

    summary_sheet = workbook.active
    summary_sheet.title = "Summary"
    summary_rows: list[tuple[str, Any]] = [
        ("Metric", "Value"),
        ("Rule set", summary["ruleset_name"]),
        ("Rule set version", summary["ruleset_version"]),
        ("Ruleset SHA-256", summary["ruleset_sha256"]),
        ("Input file", summary["input_file"]),
        ("Input sheet", "" if summary["input_sheet"] is None else summary["input_sheet"]),
        ("Input SHA-256", summary["input_sha256"]),
        ("Total data rows", summary["total_data_rows"]),
        ("Rows with findings", summary["rows_with_findings"]),
        ("Rows with no findings", summary["clean_rows_no_findings"]),
        ("Total findings", summary["finding_count"]),
    ]
    summary_rows.extend((f"Severity: {name}", summary["severity_counts"][name]) for name in SEVERITIES)
    summary_rows.extend((f"Code: {code}", summary["finding_counts_by_code"][code]) for code in RULE_ORDER)
    summary_rows.extend(
        [
            ("What clean means", summary["clean_definition"]),
            (
                "Scope note",
                "Synthetic portfolio sample. Internal spreadsheet checks only; not contactability, "
                "deliverability, enrichment, lead scoring, approval, legal advice, or compliance certification.",
            ),
            (
                "Raw values note",
                "Input was not modified. For grouped findings, raw_value joins distinct original values "
                "in first-seen order with ' | '; row_numbers locates every involved row.",
            ),
        ]
    )
    for row_offset, (metric, value) in enumerate(summary_rows, start=1):
        if row_offset == 1:
            set_text(summary_sheet, 1, 1, "Metric")
            set_text(summary_sheet, 1, 2, "Value")
        else:
            metric_cell = set_text(summary_sheet, row_offset, 1, str(metric))
            metric_cell.font = Font(bold=True)
            if isinstance(value, int):
                summary_sheet.cell(row=row_offset, column=2, value=value)
            else:
                set_text(summary_sheet, row_offset, 2, str(value))
    style_header(summary_sheet)
    summary_sheet.column_dimensions["A"].width = 32
    summary_sheet.column_dimensions["B"].width = 112

    exceptions_sheet = workbook.create_sheet("Exceptions")
    for column_number, name in enumerate(EXCEPTION_COLUMNS, start=1):
        set_text(exceptions_sheet, 1, column_number, name)
    for row_offset, finding in enumerate(findings, start=2):
        values = [
            finding.code,
            finding.severity,
            finding.record_id,
            ";".join(str(number) for number in finding.row_numbers),
            finding.field,
            finding.raw_value,
            finding.message,
        ]
        for column_number, value in enumerate(values, start=1):
            if column_number == 4:
                set_text(exceptions_sheet, row_offset, column_number, value, horizontal="center")
            else:
                set_text(exceptions_sheet, row_offset, column_number, value)
        fill = severity_fills.get(finding.severity)
        if fill is not None:
            for column_number in range(1, len(EXCEPTION_COLUMNS) + 1):
                exceptions_sheet.cell(row=row_offset, column=column_number).fill = fill
        exceptions_sheet.cell(row=row_offset, column=1).font = Font(bold=True)
    style_header(exceptions_sheet)
    exceptions_sheet.auto_filter.ref = f"A1:{get_column_letter(len(EXCEPTION_COLUMNS))}{exceptions_sheet.max_row}"
    for column_number, width in enumerate((29, 10, 24, 14, 16, 52, 82), start=1):
        exceptions_sheet.column_dimensions[get_column_letter(column_number)].width = width

    review_sheet = workbook.create_sheet("Input_Review")
    review_headers = ["source_row", *headers, "finding_count", "finding_codes", "finding_severities"]
    for column_number, name in enumerate(review_headers, start=1):
        set_text(review_sheet, 1, column_number, name)
    findings_by_row: dict[int, list[Finding]] = {}
    for finding in findings:
        for row_number in finding.row_numbers:
            findings_by_row.setdefault(row_number, []).append(finding)
    for row_offset, source_row in enumerate(rows, start=2):
        related = findings_by_row.get(source_row.row_number, [])
        codes = _unique_strings(finding.code for finding in related)
        severities = _unique_strings(finding.severity for finding in related)
        source_row_cell = review_sheet.cell(row=row_offset, column=1, value=source_row.row_number)
        source_row_cell.alignment = Alignment(vertical="top", horizontal="center")
        for column_offset, header in enumerate(headers, start=2):
            set_text(review_sheet, row_offset, column_offset, source_row.values[header])
        count_col = len(headers) + 2
        count_cell = review_sheet.cell(row=row_offset, column=count_col, value=len(related))
        count_cell.alignment = Alignment(vertical="top", horizontal="center")
        set_text(review_sheet, row_offset, count_col + 1, ";".join(codes))
        set_text(review_sheet, row_offset, count_col + 2, ";".join(severities))
        if related:
            worst = min((finding.severity for finding in related), key=lambda severity: severity_rank.get(severity, 99))
            fill = severity_fills.get(worst)
            if fill is not None:
                for column_number in range(1, len(review_headers) + 1):
                    review_sheet.cell(row=row_offset, column=column_number).fill = fill
    style_header(review_sheet)
    review_sheet.auto_filter.ref = f"A1:{get_column_letter(len(review_headers))}{review_sheet.max_row}"
    for column_number, header in enumerate(review_headers, start=1):
        width = 12 if header == "source_row" else min(max(len(header) + 2, 16), 42)
        if header in ("finding_codes", "finding_severities"):
            width = 42
        review_sheet.column_dimensions[get_column_letter(column_number)].width = width

    buffer = io.BytesIO()
    workbook.save(buffer)
    return _stabilize_xlsx(buffer.getvalue())


def run_qa(
    input_path: str | Path,
    rules_path: str | Path,
    out_dir: str | Path,
    *,
    workbook_path: str | Path | None = None,
    sheet_name: str | None = None,
) -> dict[str, Any]:
    """Run all checks in memory, then write deterministic report artifacts.

    The input and rules files are opened read-only. Outputs that would collide
    with the input, rules, or another output are rejected before writing.
    """
    input_file = Path(input_path)
    rules_file = Path(rules_path)
    out_path = Path(out_dir)
    rules, rules_sha256 = load_rules(rules_file)
    try:
        input_bytes = input_file.read_bytes()
    except OSError as exc:
        raise InputError(f"Input file not found or unreadable: {input_file}") from exc
    input_sha256 = sha256_bytes(input_bytes)
    table = load_table(input_file, sheet_name=sheet_name)
    report = build_report(
        table,
        rules,
        input_name=input_file.name,
        input_sha256=input_sha256,
        ruleset_sha256=rules_sha256,
    )
    exceptions_bytes = _exceptions_to_csv_bytes(report["findings"])
    summary_json_bytes = _summary_to_json_bytes(report["summary"])
    summary_csv_bytes = _summary_to_csv_bytes(report["summary"])
    workbook_bytes = _build_workbook_bytes(report) if workbook_path is not None else None

    outputs: dict[str, Path] = {
        "exceptions": out_path / "exceptions.csv",
        "summary_json": out_path / "summary.json",
        "summary_csv": out_path / "summary.csv",
    }
    if workbook_path is not None:
        outputs["workbook"] = Path(workbook_path)
    protected = {input_file.resolve(), rules_file.resolve()}
    seen_targets: set[Path] = set()
    for target in outputs.values():
        resolved = target.resolve()
        if resolved in protected:
            raise OutputError(f"Refusing to overwrite an input or rules file: {target}")
        if resolved in seen_targets:
            raise OutputError(f"Two outputs resolve to the same path: {target}")
        seen_targets.add(resolved)
    try:
        out_path.mkdir(parents=True, exist_ok=True)
        if workbook_path is not None:
            Path(workbook_path).parent.mkdir(parents=True, exist_ok=True)
        outputs["exceptions"].write_bytes(exceptions_bytes)
        outputs["summary_json"].write_bytes(summary_json_bytes)
        outputs["summary_csv"].write_bytes(summary_csv_bytes)
        if workbook_path is not None and workbook_bytes is not None:
            outputs["workbook"].write_bytes(workbook_bytes)
    except OSError as exc:
        raise OutputError(f"Could not write outputs: {exc}") from exc
    return {"summary": report["summary"], "findings": report["findings"], "outputs": outputs}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lead_preqa.py",
        description=(
            "Local, deterministic internal QA of a CSV/TSV/XLSX of already manually approved leads. "
            "Reports exceptions; never edits the input, uses the network, scores, enriches, or approves leads."
        ),
    )
    parser.add_argument("--input", required=True, help="Input .csv, .tsv, or .xlsx file (read-only).")
    parser.add_argument("--rules", required=True, help="Rules JSON file (read-only).")
    parser.add_argument("--out-dir", required=True, help="Directory for exceptions.csv, summary.json, summary.csv.")
    parser.add_argument(
        "--workbook",
        default=None,
        help="Optional path for an annotated .xlsx report (requires openpyxl).",
    )
    parser.add_argument("--sheet", default=None, help="Worksheet name for .xlsx input; ignored/error for CSV/TSV.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = run_qa(
            args.input,
            args.rules,
            args.out_dir,
            workbook_path=args.workbook,
            sheet_name=args.sheet,
        )
    except LeadPreQAError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    summary = result["summary"]
    severity_counts = summary["severity_counts"]
    print(
        f"Checked {summary['total_data_rows']} data rows: "
        f"{summary['rows_with_findings']} with findings; "
        f"{summary['clean_rows_no_findings']} with no findings under this ruleset."
    )
    print(
        f"Findings: {summary['finding_count']} "
        f"(high={severity_counts['high']}, medium={severity_counts['medium']}, low={severity_counts['low']})"
    )
    print(f"Wrote outputs to {Path(args.out_dir)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
