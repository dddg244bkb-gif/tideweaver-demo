#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic, local, synthetic-data reconciliation QA demo.

Layers:
  1. Valid order events linked to a payout  ->  payout amount
  2. Bank deposit with an explicit payout_id token  ->  payout amount

Only the Python standard library is required. openpyxl is optional and used
only to render a human-readable workbook; CSV and JSON are the canonical outputs.
Security/validity contracts: strict CSV parsing, bounded fixed-decimal money tokens with
Decimal precision 200, a lexical payout_id contract, literal-string xlsx cells, and
apostrophe-neutralized hazardous free text in human-review CSV exports.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
INPUT_FILES = ("orders.csv", "order_events.csv", "payouts.csv", "bank_deposits.csv")
REQUIRED_COLUMNS = {
    "orders.csv": ("order_id", "order_date", "currency", "customer_ref"),
    "order_events.csv": ("event_id", "order_id", "event_date", "event_type", "amount", "currency", "payout_id", "memo"),
    "payouts.csv": ("payout_id", "payout_date", "batch_id", "amount", "currency", "rounding_adjustment"),
    "bank_deposits.csv": ("bank_txn_id", "value_date", "amount", "currency", "bank_reference"),
}
EVENT_TYPES = ("sale", "fee", "refund", "chargeback", "reserve_hold", "reserve_release")
EVENT_SIGN = {"sale": 1, "reserve_release": 1, "fee": -1, "refund": -1, "chargeback": -1, "reserve_hold": -1}
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]+")

# Money contract: fixed decimal tokens only (no exponent/underscores/thousands separators).
# Every token has at most MAX_INT_DIGITS integer digits and at most the field's max_places
# fractional digits (<= 4). All reconciliation arithmetic runs under DECIMAL_PRECISION = 200:
# a single value needs <= 19 significant digits (15 integer + 4 fractional); summing N of
# them needs <= 19 + ceil(log10(N)) digits, so 200 digits is exact for N < 10**180 entries
# (far beyond any dataset that can fit in memory). No rounding occurs in sums/subtractions.
MAX_INT_DIGITS = 15
MAX_FRACTION_PLACES = 4
DECIMAL_PRECISION = 200
MONEY_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# payout_id contract (case-sensitive ASCII token): prefix starts with an uppercase letter,
# 1-12 chars [A-Z0-9], one '-' or '_' separator, suffix 3-24 chars [A-Z0-9] containing at
# least one digit; total length 5-37. This keeps every valid id a single TOKEN_RE token and
# rejects dots/slashes/non-ASCII/pure numeric/short generic tokens that bank memos collide with.
PAYOUT_ID_PATTERN = r"^[A-Z][A-Z0-9]{0,11}[-_](?=[A-Z0-9]*[0-9])[A-Z0-9]{3,24}$"
PAYOUT_ID_RE = re.compile(r"[A-Z][A-Z0-9]{0,11}[-_](?=[A-Z0-9]*[0-9])[A-Z0-9]{3,24}")
FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")
FORMULA_LEADING_STRIP = " \t\r\n"
XLSX_NAME = "recon_qa_demo.xlsx"
CANONICAL_OUTPUT_FILES = ("summary.json", "summary.csv", "payout_reconciliation.csv", "bank_matches.csv", "exceptions.csv", "order_components.csv")
# Columns that are legitimate generated numerics (money strings / counts / lag days) and must
# never receive the CSV apostrophe prefix, even when a negative number starts with '-'.
NUMERIC_CSV_COLUMNS = {
    "summary.csv": frozenset({"value"}),  # true/false, tolerance, counts, signed totals, hashes: no external free text
    "payout_reconciliation.csv": frozenset({"payout_amount", "order_net", "order_rounding_adjustment", "order_difference", "bank_amount", "bank_difference", "bank_lag_days"}),
    "bank_matches.csv": frozenset({"bank_amount", "payout_amount", "difference", "lag_days"}),
    "exceptions.csv": frozenset({"expected_amount", "actual_amount", "difference"}),
    "order_components.csv": frozenset({"amount", "event_count"}),
}

PAYOUT_COLUMNS = [
    "payout_id", "batch_id", "payout_date", "currency", "payout_amount", "order_net",
    "order_rounding_adjustment", "order_difference", "order_status", "bank_txn_id",
    "bank_value_date", "bank_amount", "bank_difference", "bank_lag_days", "bank_status",
    "event_ids", "detail",
]
BANK_COLUMNS = [
    "bank_txn_id", "value_date", "currency", "bank_amount", "bank_reference",
    "referenced_payout_id", "payout_date", "payout_amount", "difference", "lag_days",
    "status", "detail",
]
EXCEPTION_COLUMNS = [
    "exception_id", "layer", "code", "severity", "record_id", "related_id", "row_refs",
    "currency", "expected_amount", "actual_amount", "difference", "description", "review_action",
]
COMPONENT_COLUMNS = ["payout_id", "order_id", "event_type", "amount", "event_count", "component_status"]


class InputError(ValueError):
    """An input file or configuration cannot be used."""


@dataclass(frozen=True)
class Payout:
    payout_id: str
    payout_date: date
    batch_id: str
    amount: Decimal
    currency: str
    rounding_adjustment: Decimal
    source_row: int


@dataclass(frozen=True)
class Event:
    event_id: str
    order_id: str
    event_date: date
    event_type: str
    amount: Decimal
    currency: str
    payout_id: str
    source_row: int


@dataclass(frozen=True)
class BankDeposit:
    bank_txn_id: str
    value_date: date
    amount: Decimal
    currency: str
    bank_reference: str
    source_row: int


@dataclass
class Issue:
    layer: str
    code: str
    record_id: str
    related_id: str = ""
    row_refs: str = ""
    currency: str = ""
    expected_amount: str = ""
    actual_amount: str = ""
    difference: str = ""
    description: str = ""
    review_action: str = ""
    severity: str = "manual_review"


def money_str(value: Decimal | None) -> str:
    """Exact decimal text, at least two fractional digits, no scientific notation."""
    if value is None:
        return ""
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    if value == 0:
        value = Decimal(0)
    text = format(value, "f")
    if "." not in text:
        return text + ".00"
    whole, frac = text.split(".", 1)
    frac = frac.rstrip("0")
    if len(frac) < 2:
        frac = frac.ljust(2, "0")
    return f"{whole}.{frac}"


def parse_decimal_value(raw: Any, *, max_places: int, zero_ok: bool = False) -> Decimal:
    text = ("" if raw is None else str(raw)).strip()
    if not text:
        raise ValueError("金额为空")
    if not MONEY_RE.fullmatch(text):
        raise ValueError(f"金额 {text!r} 须为固定十进制写法（可选负号、数字、至多 {max_places} 位小数；不接受科学计数法/千分位/下划线）")
    unsigned = text[1:] if text.startswith("-") else text
    whole, _dot, frac = unsigned.partition(".")
    if len(whole) > MAX_INT_DIGITS:
        raise ValueError(f"金额 {text!r} 整数部分超过 {MAX_INT_DIGITS} 位上限")
    if len(frac) > max_places:
        raise ValueError(f"金额 {text!r} 超过 {max_places} 位小数")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"无法解析金额 {text!r}") from exc
    if not value.is_finite():
        raise ValueError("金额必须是有限数字")
    if value == 0:
        if not zero_ok:
            raise ValueError("金额不能为 0")
        return Decimal(0)
    return value


def parse_iso_date(raw: Any) -> date:
    text = ("" if raw is None else str(raw)).strip()
    if not DATE_RE.fullmatch(text):
        raise ValueError(f"日期须严格为 YYYY-MM-DD: {text!r}")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"日期不是有效的 YYYY-MM-DD: {text!r}") from exc


def valid_payout_id(text: str) -> bool:
    return isinstance(text, str) and PAYOUT_ID_RE.fullmatch(text) is not None


def payout_id_contract_message() -> str:
    return ("payout_id 须符合契约 " + PAYOUT_ID_PATTERN + "：仅允许 ASCII 大写字母/数字及一个 '-' 或 '_' 分隔；"
            "前缀 1-12 位（首字符大写字母）、后缀 3-24 位且至少含一位数字，总长 5-37；"
            "拒绝点号/斜杠/冒号/井号/非 ASCII/空格/小写/纯数字/无数字后缀/过短通用 token。")

def parse_currency(raw: Any) -> str:
    text = ("" if raw is None else str(raw)).strip()
    if not re.fullmatch(r"[A-Z]{3}", text):
        raise ValueError(f"币种须为 3 位大写字母，实际 {text!r}")
    return text


def read_csv_table(path: Path, required: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    """Strictly parse a CSV table. Returns (physical_start_line, row) with 1-based physical
    line numbers including the header (header = line 1). Embedded newlines inside quoted
    fields are allowed; the reported line is the record's first physical line. Unclosed
    quotes, stray characters after a closing quote, and row-width mismatches raise InputError."""
    if not path.is_file():
        raise InputError(f"缺少输入文件: {path}")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            header: list[str] | None = None
            headers: list[str] = []
            rows: list[tuple[int, dict[str, str]]] = []
            line_before = 0
            while True:
                try:
                    record = next(reader)
                except StopIteration:
                    break
                except csv.Error as exc:
                    raise InputError(
                        f"{path.name} CSV 结构错误（物理第 {line_before + 1} 行起，解析至第 {reader.line_num} 行）: {exc}"
                    ) from exc
                start_line = line_before + 1
                line_before = reader.line_num
                if not record:
                    continue  # blank physical line
                if header is None:
                    header = record
                    headers = [h.strip() for h in header]
                    if any(not h for h in headers):
                        raise InputError(f"{path.name} 表头含空列名")
                    if len(set(headers)) != len(headers):
                        raise InputError(f"{path.name} 表头含重复列名")
                    missing = [c for c in required if c not in headers]
                    if missing:
                        raise InputError(f"{path.name} 缺少列: {', '.join(missing)}")
                    continue
                if len(record) != len(header):
                    raise InputError(
                        f"{path.name} 物理第 {start_line} 行列数与表头不一致（表头 {len(header)} 列，实际 {len(record)} 列）"
                    )
                row = {headers[i]: record[i].strip() for i in range(len(header))}
                rows.append((start_line, row))
            if header is None:
                raise InputError(f"输入文件为空或缺少表头: {path}")
            return rows
    except InputError:
        raise
    except (OSError, UnicodeError, csv.Error) as exc:
        raise InputError(f"读取 {path} 失败: {exc}") from exc


def csv_safe_text(value: Any) -> Any:
    """Human-review CSV only: prefix free text that could start a spreadsheet formula with
    an apostrophe (OWASP-style). Leading spaces/tabs/CR/LF before a trigger also count.
    Legitimate numeric columns are exempted by the caller via NUMERIC_CSV_COLUMNS."""
    if not isinstance(value, str) or value == "":
        return value
    probe = value.lstrip(FORMULA_LEADING_STRIP)
    if value[0] in FORMULA_TRIGGERS or (probe and probe[0] in FORMULA_TRIGGERS):
        return "'" + value
    return value

def extract_tokens(text: str) -> set[str]:
    return set(TOKEN_RE.findall(text or ""))


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_csv_file(path: Path, columns: list[str], rows: list[dict[str, Any]],
                   numeric_columns: frozenset[str] = frozenset()) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            out: dict[str, Any] = {}
            for col in columns:
                val = row.get(col)
                if val is None:
                    val = ""
                if col not in numeric_columns and isinstance(val, str):
                    val = csv_safe_text(val)
                out[col] = val
            writer.writerow(out)


def _reconcile(input_dir: Path, tolerance_override: str | None = None) -> dict[str, Any]:
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        raise InputError(f"输入目录不存在: {input_dir}")

    config_path = input_dir / "config.json"
    config: dict[str, Any] = {}
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise InputError(f"config.json 无法解析: {exc}") from exc
        if not isinstance(config, dict):
            raise InputError("config.json 顶层必须是对象")
    tolerance_raw = tolerance_override if tolerance_override is not None else config.get("rounding_tolerance", "0.01")
    try:
        tolerance = parse_decimal_value(tolerance_raw, max_places=4, zero_ok=True)
    except ValueError as exc:
        raise InputError(f"rounding_tolerance 无效: {exc}") from exc
    if tolerance < 0:
        raise InputError("rounding_tolerance 不能为负数")

    raw_tables = {name: read_csv_table(input_dir / name, REQUIRED_COLUMNS[name]) for name in INPUT_FILES}
    raw_orders = raw_tables["orders.csv"]
    raw_events = raw_tables["order_events.csv"]
    raw_payouts = raw_tables["payouts.csv"]
    raw_bank = raw_tables["bank_deposits.csv"]

    # ---------- 0. payout_id lexical contract (fail-closed, before reconciliation) ----------
    for line, row in raw_payouts:
        pid = row["payout_id"]
        if pid and not valid_payout_id(pid):
            raise InputError(f"payouts.csv 物理第 {line} 行 payout_id={pid!r} 无效；{payout_id_contract_message()}")
    for line, row in raw_events:
        pid = row["payout_id"]
        if pid and not valid_payout_id(pid):
            raise InputError(f"order_events.csv 物理第 {line} 行 payout_id={pid!r} 无效；{payout_id_contract_message()}")

    input_hashes = {name: sha256_file(input_dir / name) for name in INPUT_FILES}
    if config_path.is_file():
        input_hashes["config.json"] = sha256_file(config_path)

    issues: list[Issue] = []

    def add_issue(layer: str, code: str, record_id: str, **kwargs: Any) -> None:
        issues.append(Issue(layer=layer, code=code, record_id=record_id, **kwargs))

    # ---------- 1. Orders: validate master data, duplicate order ids are unusable ----------
    order_groups: dict[str, list[tuple[int, dict[str, str]]]] = defaultdict(list)
    for line, row in raw_orders:
        order_groups[row["order_id"]].append((line, row))
    orders: dict[str, dict[str, Any]] = {}
    for oid, items in order_groups.items():
        if not oid:
            for line, _row in items:
                add_issue("orders", "INVALID_ORDER", f"order@line-{line}", row_refs=str(line),
                          description="订单主档的 order_id 为空。",
                          review_action="补齐订单主档标识后重跑。")
            continue
        if len(items) > 1:
            lines = ",".join(str(line) for line, _ in items)
            add_issue("orders", "DUPLICATE_ORDER_ID", oid, row_refs=lines,
                      description=f"订单主档 order_id={oid} 出现 {len(items)} 行；无法判断哪条有效，相关事件全部隔离。",
                      review_action="核对订单主档并作废/删除重复行后重跑。")
            continue
        line, row = items[0]
        errs: list[str] = []
        try:
            order_date = parse_iso_date(row["order_date"])
        except ValueError as exc:
            errs.append(str(exc)); order_date = None
        try:
            currency = parse_currency(row["currency"])
        except ValueError as exc:
            errs.append(str(exc)); currency = ""
        if not row["customer_ref"]:
            errs.append("customer_ref 为空（合成场景请用 SYN- 开头虚构编号）")
        if errs:
            add_issue("orders", "INVALID_ORDER", oid, row_refs=str(line), currency=currency,
                      description="；".join(errs),
                      review_action="修正订单主档的日期、币种及虚构客户编号后重跑。")
        else:
            orders[oid] = {"order_date": order_date, "currency": currency, "customer_ref": row["customer_ref"], "source_row": line}

    # ---------- 2. Payouts: validate master data, duplicates/invalid rows are isolated ----------
    payout_groups: dict[str, list[tuple[int, dict[str, str]]]] = defaultdict(list)
    for line, row in raw_payouts:
        payout_groups[row["payout_id"]].append((line, row))
    all_payout_ids = {pid for pid in payout_groups if pid}
    payouts: dict[str, Payout] = {}
    payout_problem: dict[str, str] = {}
    for pid, items in payout_groups.items():
        if not pid:
            for line, _row in items:
                add_issue("payout", "INVALID_PAYOUT", f"payout@line-{line}", row_refs=str(line),
                          description="payout 主档的 payout_id 为空。",
                          review_action="补齐 payout_id 后重跑。")
            continue
        if len(items) > 1:
            lines = ",".join(str(line) for line, _ in items)
            payout_problem[pid] = "DUPLICATE_PAYOUT_ID"
            add_issue("payout", "DUPLICATE_PAYOUT_ID", pid, row_refs=lines,
                      description=f"payout 主档 payout_id={pid} 出现 {len(items)} 行；金额归属不明，订单层与银行层都不自动匹配。",
                      review_action="核对结算单主档，保留唯一有效记录后重跑。")
            continue
        line, row = items[0]
        errs = []
        try:
            payout_date = parse_iso_date(row["payout_date"])
        except ValueError as exc:
            errs.append(str(exc)); payout_date = None
        batch_id = row["batch_id"]
        if not batch_id:
            errs.append("batch_id 为空")
        try:
            amount = parse_decimal_value(row["amount"], max_places=2)
            if amount <= 0:
                errs.append("payout amount 必须大于 0")
        except ValueError as exc:
            errs.append(str(exc)); amount = None
        try:
            currency = parse_currency(row["currency"])
        except ValueError as exc:
            errs.append(str(exc)); currency = ""
        adj_raw = row["rounding_adjustment"]
        try:
            adj = parse_decimal_value(adj_raw, max_places=4, zero_ok=True) if adj_raw else Decimal(0)
        except ValueError as exc:
            errs.append("rounding_adjustment: " + str(exc)); adj = None
        if errs:
            payout_problem[pid] = "INVALID_PAYOUT"
            add_issue("payout", "INVALID_PAYOUT", pid, row_refs=str(line), currency=currency,
                      description="；".join(errs),
                      review_action="修正 payout 主档字段（日期、批次、正金额最多 2 位小数、币种、舍入调整最多 4 位小数）后重跑。")
        else:
            payouts[pid] = Payout(pid, payout_date, batch_id, amount, currency, adj, line)

    # ---------- 3. Order events: validate, quarantine duplicates and invalid evidence ----------
    event_groups: dict[str, list[tuple[int, dict[str, str]]]] = defaultdict(list)
    for line, row in raw_events:
        event_groups[row["event_id"]].append((line, row))
    blocked_evidence: dict[str, set[str]] = defaultdict(set)
    events_by_payout: dict[str, list[Event]] = defaultdict(list)
    valid_events: list[Event] = []

    for eid, items in event_groups.items():
        if not eid:
            for line, row in items:
                pid_ref = row["payout_id"]
                if pid_ref:
                    blocked_evidence[pid_ref].add("INVALID_EVENT")
                add_issue("orders", "INVALID_EVENT", f"event@line-{line}", row_refs=str(line),
                          related_id=pid_ref, currency=row["currency"],
                          description="订单事件 event_id 为空，无法确认唯一性，该行不进入净额。",
                          review_action="补齐唯一 event_id 后重跑。")
            continue
        if len(items) > 1:
            lines = ",".join(str(line) for line, _ in items)
            for _line, row in items:
                if row["payout_id"]:
                    blocked_evidence[row["payout_id"]].add("DUPLICATE_EVENT_ID")
            add_issue("orders", "DUPLICATE_EVENT_ID", eid, row_refs=lines,
                      description=f"event_id={eid} 出现 {len(items)} 行；所有副本都被隔离（不去重后照算），所关联 payout 的订单层不自动出数。",
                      review_action="核对原始订单事件，仅保留一笔经确认的记录后重跑。")
            continue

        line, row = items[0]
        intrinsic: list[str] = []
        event_type = row["event_type"]
        if event_type not in EVENT_TYPES:
            intrinsic.append(f"event_type={event_type!r} 不在允许集合 {list(EVENT_TYPES)}")
        try:
            event_date = parse_iso_date(row["event_date"])
        except ValueError as exc:
            intrinsic.append(str(exc)); event_date = None
        try:
            amount = parse_decimal_value(row["amount"], max_places=4)
        except ValueError as exc:
            intrinsic.append(str(exc)); amount = None
        if event_type in EVENT_SIGN and amount is not None:
            expected_sign = EVENT_SIGN[event_type]
            if (amount > 0) != (expected_sign > 0):
                intrinsic.append(f"{event_type} 的带符号金额符号错误（应为{'正' if expected_sign > 0 else '负'}数，实际 {money_str(amount)}）")
        try:
            currency = parse_currency(row["currency"])
        except ValueError as exc:
            intrinsic.append(str(exc)); currency = ""
        order_id = row["order_id"]
        payout_id = row["payout_id"]
        if not order_id:
            intrinsic.append("order_id 为空")
        if not payout_id:
            intrinsic.append("payout_id 为空")

        if intrinsic:
            if payout_id:
                blocked_evidence[payout_id].add("INVALID_EVENT")
            add_issue("orders", "INVALID_EVENT", eid, row_refs=str(line), related_id=order_id or payout_id,
                      currency=currency, description="；".join(intrinsic),
                      review_action="核对事件类型、带符号金额（最多 4 位小数）、日期及归属后重跑。")
            continue

        errs = []
        if order_id not in orders:
            errs.append(f"order_id={order_id} 不存在或订单主档无效")
        if payout_id not in payouts:
            errs.append(f"payout_id={payout_id} 不存在、重复或主档无效")
        currency_mismatch = False
        if order_id in orders and orders[order_id]["currency"] != currency:
            currency_mismatch = True
            errs.append(f"事件币种 {currency} 与订单主档 {orders[order_id]['currency']} 不一致")
        if payout_id in payouts and payouts[payout_id].currency != currency:
            currency_mismatch = True
            errs.append(f"事件币种 {currency} 与 payout 币种 {payouts[payout_id].currency} 不一致")
        if errs:
            if order_id not in orders:
                code = "EVENT_UNKNOWN_ORDER"
            elif payout_id not in payouts:
                code = "EVENT_UNKNOWN_PAYOUT"
            else:
                code = "EVENT_CURRENCY_MISMATCH"
            if payout_id in payouts:
                blocked_evidence[payout_id].add(code)
            add_issue("orders", code, eid, row_refs=str(line), related_id=f"{order_id}|{payout_id}",
                      currency=currency, description="；".join(errs),
                      review_action="核对事件引用的订单主档、payout 主档及币种；不要手工归并到其他 payout。")
            continue

        event = Event(eid, order_id, event_date, event_type, amount, currency, payout_id, line)
        valid_events.append(event)
        events_by_payout[payout_id].append(event)

    # ---------- 4. Bank deposits: validate and isolate duplicate transaction ids ----------
    bank_groups: dict[str, list[tuple[int, dict[str, str]]]] = defaultdict(list)
    for line, row in raw_bank:
        bank_groups[row["bank_txn_id"]].append((line, row))
    all_bank_ids = {bid for bid in bank_groups if bid}
    bank_valid: dict[str, BankDeposit] = {}
    blocked_bank: dict[str, set[str]] = defaultdict(set)

    for bid, items in bank_groups.items():
        if not bid:
            for line, row in items:
                refs = sorted(extract_tokens(row["bank_reference"]) & all_payout_ids)
                for pid in refs:
                    if pid in payouts:
                        blocked_bank[pid].add("INVALID_BANK_ROW")
                add_issue("bank", "INVALID_BANK_ROW", f"bank@line-{line}", row_refs=str(line),
                          related_id="|".join(refs), currency=row["currency"],
                          description="银行入账的 bank_txn_id 为空，重复性无法判断，不进入自动匹配。",
                          review_action="补齐银行流水唯一编号后重跑。")
            continue
        if len(items) > 1:
            lines = ",".join(str(line) for line, _ in items)
            refs: set[str] = set()
            for _line, row in items:
                refs |= extract_tokens(row["bank_reference"]) & all_payout_ids
            for pid in sorted(refs):
                if pid in payouts:
                    blocked_bank[pid].add("DUPLICATE_BANK_TXN_ID")
            add_issue("bank", "DUPLICATE_BANK_TXN_ID", bid, row_refs=lines, related_id="|".join(sorted(refs)),
                      description=f"bank_txn_id={bid} 出现 {len(items)} 行；所有副本均被隔离，相关 payout 不自动匹配银行入账。",
                      review_action="核对银行回单，仅保留一笔真实入账后重跑。")
            continue
        line, row = items[0]
        errs = []
        try:
            value_date = parse_iso_date(row["value_date"])
        except ValueError as exc:
            errs.append(str(exc)); value_date = None
        try:
            amount = parse_decimal_value(row["amount"], max_places=2)
            if amount <= 0:
                errs.append("银行入账 amount 必须大于 0")
        except ValueError as exc:
            errs.append(str(exc)); amount = None
        try:
            currency = parse_currency(row["currency"])
        except ValueError as exc:
            errs.append(str(exc)); currency = ""
        if errs:
            # Any nonempty bank row that references valid payout id(s) but fails validation
            # quarantines its evidence and blocks automatic bank matching for those payouts,
            # exactly like duplicate/ambiguous bank evidence. Unknown/unparseable references
            # never block unrelated payouts.
            refs = sorted(extract_tokens(row["bank_reference"]) & all_payout_ids)
            for pid in refs:
                if pid in payouts:
                    blocked_bank[pid].add("INVALID_BANK_ROW")
            add_issue("bank", "INVALID_BANK_ROW", bid, related_id="|".join(refs), row_refs=str(line), currency=currency,
                      description="；".join(errs),
                      review_action="修正银行入账的日期、正金额（最多 2 位小数）或币种后重跑。")
        else:
            bank_valid[bid] = BankDeposit(bid, value_date, amount, currency, row["bank_reference"], line)

    # ---------- 5. Bank matching: explicit, unique payout_id token only ----------
    def make_bank_row(bid: str, *, dep: BankDeposit | None = None, referenced: str = "", payout: Payout | None = None,
                      difference: Decimal | None = None, lag: int | None = None, status: str = "MANUAL_REVIEW",
                      detail: str = "") -> dict[str, str]:
        return {
            "bank_txn_id": bid,
            "value_date": dep.value_date.isoformat() if dep else "",
            "currency": dep.currency if dep else "",
            "bank_amount": money_str(dep.amount) if dep else "",
            "bank_reference": dep.bank_reference if dep else "",
            "referenced_payout_id": referenced,
            "payout_date": payout.payout_date.isoformat() if payout else "",
            "payout_amount": money_str(payout.amount) if payout else "",
            "difference": money_str(difference) if difference is not None else "",
            "lag_days": str(lag) if lag is not None else "",
            "status": status,
            "detail": detail,
        }

    bank_out: dict[str, dict[str, str]] = {}
    for bid in sorted(all_bank_ids - set(bank_valid)):
        bank_out[bid] = make_bank_row(bid, status="MANUAL_REVIEW", detail="银行流水主档重复或字段无效，已隔离，见例外清单。")

    immediate_refs: dict[str, list[str]] = defaultdict(list)
    for bid in sorted(bank_valid):
        dep = bank_valid[bid]
        tokens = extract_tokens(dep.bank_reference)
        refs = sorted(tokens & all_payout_ids)
        if not refs:
            code = "BANK_MISSING_REFERENCE"
            if not dep.bank_reference:
                desc = "银行摘要为空，没有可核对的 payout_id；不按金额与日期猜测归属。"
            else:
                desc = "银行摘要切分后没有任何 token 精确命中 payout_id；不按金额与日期猜测归属。"
            add_issue("bank", code, bid, row_refs=str(dep.source_row), currency=dep.currency,
                      actual_amount=money_str(dep.amount), description=desc,
                      review_action="向银行/收单方核对回单与结算批次，补充明确付款引用后人工确认，不做自动归并。")
            bank_out[bid] = make_bank_row(bid, dep=dep, status="UNMATCHED", detail=desc)
            continue
        invalid_refs = [pid for pid in refs if pid not in payouts]
        if invalid_refs:
            for pid in refs:
                if pid in payouts:
                    blocked_bank[pid].add("BANK_PAYOUT_EVIDENCE_INVALID")
            desc = f"银行摘要引用的 payout 主档重复或无效: {', '.join(invalid_refs)}；不自动匹配。"
            add_issue("bank", "BANK_PAYOUT_EVIDENCE_INVALID", bid, related_id="|".join(invalid_refs),
                      row_refs=str(dep.source_row), currency=dep.currency, actual_amount=money_str(dep.amount),
                      description=desc, review_action="先修复 payout 主档，再按唯一引用复核银行入账。")
            bank_out[bid] = make_bank_row(bid, dep=dep, referenced="|".join(refs), status="MANUAL_REVIEW", detail=desc)
            continue
        if len(refs) > 1:
            desc = f"银行摘要同时包含多个 payout_id token: {', '.join(refs)}；一笔入账无法唯一归属，不自动匹配。"
            add_issue("bank", "BANK_AMBIGUOUS_REFERENCE", bid, related_id="|".join(refs),
                      row_refs=str(dep.source_row), currency=dep.currency, actual_amount=money_str(dep.amount),
                      description=desc, review_action="核对银行回单，按实际结算单拆清归属；系统不猜测或按金额分摊。")
            for pid in refs:
                blocked_bank[pid].add("BANK_AMBIGUOUS_REFERENCE")
            bank_out[bid] = make_bank_row(bid, dep=dep, referenced="|".join(refs), status="MANUAL_REVIEW", detail=desc)
            continue
        immediate_refs[refs[0]].append(bid)

    for pid, bids in sorted(immediate_refs.items()):
        if len(bids) > 1:
            desc = f"payout {pid} 被 {len(bids)} 笔银行流水同时引用: {', '.join(bids)}；不自动选择其中一笔。"
            for bid in bids:
                dep = bank_valid[bid]
                add_issue("bank", "BANK_MULTIPLE_REFERENCES", bid, related_id=pid, row_refs=str(dep.source_row),
                          currency=dep.currency, expected_amount=money_str(payouts[pid].amount),
                          actual_amount=money_str(dep.amount), description=desc,
                          review_action="核对哪一笔是真实到账；其余作为重复/错误入账另行人工处理。")
                bank_out[bid] = make_bank_row(bid, dep=dep, referenced=pid, payout=payouts[pid], status="MANUAL_REVIEW", detail=desc)
            blocked_bank[pid].add("BANK_MULTIPLE_REFERENCES")

    bank_view: dict[str, dict[str, Any]] = {}
    for pid, payout in sorted(payouts.items()):
        blockers = sorted(blocked_bank.get(pid, set()))
        if blockers:
            for bid in immediate_refs.get(pid, []):
                if bid in bank_out and bank_out[bid]["status"] == "MANUAL_REVIEW":
                    # Already carries its own precise exception (e.g. every row in BANK_MULTIPLE_REFERENCES).
                    continue
                dep = bank_valid[bid]
                desc = f"payout {pid} 另有重复/歧义银行证据（{', '.join(blockers)}）；本行也不自动核平。"
                add_issue("bank", "BANK_PAYOUT_EVIDENCE_BLOCKED", bid, related_id=pid, row_refs=str(dep.source_row),
                          currency=dep.currency, expected_amount=money_str(payout.amount),
                          actual_amount=money_str(dep.amount), description=desc,
                          review_action="先解决同一 payout 的重复/歧义银行流水，再复核本行。")
                bank_out[bid] = make_bank_row(bid, dep=dep, referenced=pid, payout=payout, status="MANUAL_REVIEW", detail=desc)
            detail = f"payout 的银行证据被阻断（{', '.join(blockers)}），不自动匹配。"
            bank_view[pid] = {"status": "MANUAL_REVIEW", "bank_txn_id": "", "detail": detail}
            continue
        bids = immediate_refs.get(pid, [])
        if not bids:
            desc = "没有任何唯一引用该 payout_id 的有效银行入账；仅列未匹配，不按金额/日期猜测归属。"
            add_issue("bank", "PAYOUT_BANK_UNMATCHED", pid, related_id=payout.batch_id,
                      currency=payout.currency, expected_amount=money_str(payout.amount),
                      description=desc, review_action="向银行/收单方确认是否尚未到账或引用有误；补充真实银行证据后重跑。")
            bank_view[pid] = {"status": "UNMATCHED", "bank_txn_id": "", "detail": desc}
            continue
        bid = bids[0]
        dep = bank_valid[bid]
        lag = (dep.value_date - payout.payout_date).days
        referenced = pid
        if dep.currency != payout.currency:
            desc = f"银行入账币种 {dep.currency} 与 payout 币种 {payout.currency} 不一致；不做汇率换算、不核平。"
            add_issue("bank", "BANK_CURRENCY_MISMATCH", bid, related_id=pid, row_refs=str(dep.source_row),
                      currency=dep.currency, expected_amount=money_str(payout.amount), actual_amount=money_str(dep.amount),
                      description=desc, review_action="核对是否选错银行账户/币种，或补充换汇证据后人工处理。")
            out = make_bank_row(bid, dep=dep, referenced=referenced, payout=payout, lag=lag, status="MANUAL_REVIEW", detail=desc)
            status = "MANUAL_REVIEW"
        elif dep.amount != payout.amount:
            diff = dep.amount - payout.amount
            desc = f"银行到账 {money_str(dep.amount)} 与 payout 金额 {money_str(payout.amount)} 相差 {money_str(diff)}（银行 - payout）；不核平。"
            add_issue("bank", "BANK_AMOUNT_MISMATCH", bid, related_id=pid, row_refs=str(dep.source_row),
                      currency=dep.currency, expected_amount=money_str(payout.amount), actual_amount=money_str(dep.amount),
                      difference=money_str(diff), description=desc,
                      review_action="核对银行手续费、部分到账、退回或金额录入差异并人工处理，不以容差抹平。")
            out = make_bank_row(bid, dep=dep, referenced=referenced, payout=payout, difference=diff, lag=lag,
                                status="MANUAL_REVIEW", detail=desc)
            status = "MANUAL_REVIEW"
        elif dep.value_date < payout.payout_date:
            desc = f"银行到账日 {dep.value_date.isoformat()} 早于 payout 日期 {payout.payout_date.isoformat()}（lag={lag} 天）；时间倒挂，不自动核平。"
            add_issue("bank", "BANK_PREDATES_PAYOUT", bid, related_id=pid, row_refs=str(dep.source_row),
                      currency=dep.currency, expected_amount=money_str(payout.amount), actual_amount=money_str(dep.amount),
                      difference="0.00", description=desc,
                      review_action="核对日期是否录错，或该到账是否实际属于其他结算单。")
            out = make_bank_row(bid, dep=dep, referenced=referenced, payout=payout, difference=Decimal(0), lag=lag,
                                status="MANUAL_REVIEW", detail=desc)
            status = "MANUAL_REVIEW"
        else:
            if lag == 0:
                desc = f"银行摘要唯一命中 payout {pid}，币种与金额一致，同日到账（lag=0 天）。"
            else:
                desc = f"银行摘要唯一命中 payout {pid}，币种与金额一致，跨日 {lag} 天到账（日期差只展示，不当匹配门槛）。"
            out = make_bank_row(bid, dep=dep, referenced=referenced, payout=payout, difference=Decimal(0), lag=lag,
                                status="MATCHED", detail=desc)
            status = "MATCHED"
        bank_out[bid] = out
        bank_view[pid] = {"status": status, "bank_txn_id": bid, "detail": desc}

    # ---------- 6. Payout vs constituent order events ----------
    order_view: dict[str, dict[str, Any]] = {}
    comp: dict[tuple[str, str, str], dict[str, Any]] = {}

    def add_components(pid: str, evs: list[Event], used: bool) -> None:
        for ev in evs:
            key = (pid, ev.order_id, ev.event_type)
            if key not in comp:
                comp[key] = {"amount": Decimal(0), "count": 0, "status": "used_in_order_reconciliation" if used else "partial_excluded_from_match"}
            comp[key]["amount"] += ev.amount
            comp[key]["count"] += 1
            if not used:
                comp[key]["status"] = "partial_excluded_from_match"

    def breakdown(evs: list[Event]) -> str:
        totals = {etype: Decimal(0) for etype in EVENT_TYPES}
        for ev in evs:
            totals[ev.event_type] += ev.amount
        return "; ".join(f"{etype}={money_str(totals[etype])}" for etype in EVENT_TYPES if totals[etype] != 0)

    for pid, payout in sorted(payouts.items()):
        blockers = sorted(blocked_evidence.get(pid, set()))
        evs = sorted(events_by_payout.get(pid, []), key=lambda ev: ev.source_row)
        base: dict[str, Any] = {"rounding_adjudgment": payout.rounding_adjustment, "event_ids": ";".join(sorted(ev.event_id for ev in evs))}
        if blockers:
            add_components(pid, evs, used=False)
            desc = f"关联订单事件存在阻断性证据问题（{', '.join(blockers)}）；证据不完整，不计算订单净额或差额。"
            order_view[pid] = {**base, "status": "MANUAL_REVIEW", "order_net": None, "difference": None, "detail": desc}
            continue
        if not evs:
            desc = "payout 在 order_events 中没有任何有效组成事件；缺失证据不能当成净额 0 核平。"
            add_issue("payout", "PAYOUT_MISSING_ORDER_EVIDENCE", pid, related_id=payout.batch_id,
                      currency=payout.currency, actual_amount=money_str(payout.amount), description=desc,
                      review_action="补齐该 payout 的订单/费用/退款等原始组成事件，或确认是否存在未入账的调整项。")
            order_view[pid] = {**base, "status": "MANUAL_REVIEW", "order_net": None, "difference": None, "detail": desc}
            continue
        add_components(pid, evs, used=True)
        net = sum((ev.amount for ev in evs), Decimal(0))
        diff = payout.amount - net
        adj = payout.rounding_adjustment
        parts = f"有效组成事件 {len(evs)} 条: {breakdown(evs)}"
        status = "MANUAL_REVIEW"
        if adj == 0:
            if diff == 0:
                status = "MATCHED_EXACT"
                desc = parts + "；payout 金额与订单净额一致。"
            elif abs(diff) <= tolerance:
                desc = parts + f"；差额 {money_str(diff)} 在容差 {money_str(tolerance)} 内，但 payout 未声明舍入调整，按不明小额差异转人工复核，不自动吸收。"
                add_issue("payout", "UNEXPLAINED_SMALL_DIFFERENCE", pid, related_id=payout.batch_id,
                          currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                          difference=money_str(diff), description=desc,
                          review_action="核对是否有未列示的舍入、调整或漏记；只有取得明确舍入证据后才可确认。")
            else:
                desc = parts + f"；payout 金额与订单净额相差 {money_str(diff)}（payout - order_net），超过容差 {money_str(tolerance)}，转人工复核。"
                add_issue("payout", "AMOUNT_MISMATCH", pid, related_id=payout.batch_id,
                          currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                          difference=money_str(diff), description=desc,
                          review_action="逐笔核对订单净额、费用、拒付、退款或入账调整，找到差异原因后再人工处理。")
        else:
            if diff == 0:
                desc = parts + f"；payout 声明舍入调整 {money_str(adj)}，但 payout 金额等于订单净额，声明与金额不一致，转人工复核。"
                add_issue("payout", "ROUNDING_DECLARATION_INCONSISTENT", pid, related_id=payout.batch_id,
                          currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                          difference=money_str(diff), description=desc,
                          review_action="核对舍入调整是否重复列示或金额录错，修正后重跑。")
            elif abs(adj) <= tolerance and diff == adj:
                status = "MATCHED_WITH_ROUNDING"
                desc = parts + f"；payout 声明舍入调整 {money_str(adj)}，且差额 {money_str(diff)} 与声明一致、|调整| <= 容差 {money_str(tolerance)}；按声明舍入匹配，差额与调整均原样保留展示。"
            elif abs(adj) > tolerance:
                if diff == adj:
                    desc = parts + f"；声明舍入调整 {money_str(adj)} 等于差额，但超过容差 {money_str(tolerance)}，不当作舍入核平。"
                    add_issue("payout", "ROUNDING_EXCEEDS_TOLERANCE", pid, related_id=payout.batch_id,
                              currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                              difference=money_str(diff), description=desc,
                              review_action="核对舍入声明或调整金额；超过容差的差异须逐项查清并人工处理。")
                else:
                    desc = parts + f"；payout 金额与订单净额相差 {money_str(diff)}（payout - order_net），声明的舍入调整 {money_str(adj)} 与之不一致且超过容差 {money_str(tolerance)}，转人工复核。"
                    add_issue("payout", "AMOUNT_MISMATCH", pid, related_id=payout.batch_id,
                              currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                              difference=money_str(diff), description=desc,
                              review_action="逐笔核对金额与调整声明，确认差异原因后再人工处理。")
            else:
                if abs(diff) <= tolerance:
                    desc = parts + f"；差额 {money_str(diff)} 在容差 {money_str(tolerance)} 内，但与声明的舍入调整 {money_str(adj)} 不一致，按不明小额差异转人工复核。"
                    add_issue("payout", "UNEXPLAINED_SMALL_DIFFERENCE", pid, related_id=payout.batch_id,
                              currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                              difference=money_str(diff), description=desc,
                              review_action="核对声明的舍入调整是否录错，或存在其他未列示调整；不自动吸收。")
                else:
                    desc = parts + f"；payout 金额与订单净额相差 {money_str(diff)}（payout - order_net），超过容差 {money_str(tolerance)}，转人工复核。"
                    add_issue("payout", "AMOUNT_MISMATCH", pid, related_id=payout.batch_id,
                              currency=payout.currency, expected_amount=money_str(net), actual_amount=money_str(payout.amount),
                              difference=money_str(diff), description=desc,
                              review_action="逐笔核对订单净额、费用、拒付、退款或入账调整，找到差异原因后再人工处理。")
        order_view[pid] = {**base, "status": status, "order_net": net, "difference": diff, "detail": desc}

    # ---------- 7. Reviewer-facing rows ----------
    payout_rows: list[dict[str, str]] = []
    for pid in sorted(all_payout_ids):
        if pid not in payouts:
            detail = f"订单层: payout 主档重复或无效，已隔离。 | 银行层: payout 主档重复或无效，未自动匹配。"
            payout_rows.append({
                "payout_id": pid, "batch_id": "", "payout_date": "", "currency": "", "payout_amount": "",
                "order_net": "", "order_rounding_adjustment": "", "order_difference": "", "order_status": "MANUAL_REVIEW",
                "bank_txn_id": "", "bank_value_date": "", "bank_amount": "", "bank_difference": "", "bank_lag_days": "",
                "bank_status": "MANUAL_REVIEW", "event_ids": "", "detail": detail,
            })
            continue
        payout = payouts[pid]
        ov = order_view[pid]
        bv = bank_view[pid]
        bank_row = bank_out.get(bv["bank_txn_id"]) if bv.get("bank_txn_id") else None
        detail = f"订单层: {ov['detail']} | 银行层: {bv['detail']}"
        payout_rows.append({
            "payout_id": pid,
            "batch_id": payout.batch_id,
            "payout_date": payout.payout_date.isoformat(),
            "currency": payout.currency,
            "payout_amount": money_str(payout.amount),
            "order_net": money_str(ov["order_net"]) if ov["order_net"] is not None else "",
            "order_rounding_adjustment": money_str(ov["rounding_adjudgment"]),
            "order_difference": money_str(ov["difference"]) if ov["difference"] is not None else "",
            "order_status": ov["status"],
            "bank_txn_id": bv.get("bank_txn_id", ""),
            "bank_value_date": bank_row["value_date"] if bank_row else "",
            "bank_amount": bank_row["bank_amount"] if bank_row else "",
            "bank_difference": bank_row["difference"] if bank_row else "",
            "bank_lag_days": bank_row["lag_days"] if bank_row else "",
            "bank_status": bv["status"],
            "event_ids": ov["event_ids"],
            "detail": detail,
        })

    bank_rows = [bank_out[bid] for bid in sorted(bank_out)]
    bank_rows.sort(key=lambda r: r["bank_txn_id"])

    layer_order = {"orders": 0, "payout": 1, "bank": 2}
    issues.sort(key=lambda i: (layer_order.get(i.layer, 9), i.record_id, i.code, i.related_id, i.row_refs))
    exception_rows: list[dict[str, str]] = []
    for idx, issue in enumerate(issues, start=1):
        exception_rows.append({
            "exception_id": f"EX-{idx:04d}", "layer": issue.layer, "code": issue.code, "severity": issue.severity,
            "record_id": issue.record_id, "related_id": issue.related_id, "row_refs": issue.row_refs,
            "currency": issue.currency, "expected_amount": issue.expected_amount, "actual_amount": issue.actual_amount,
            "difference": issue.difference, "description": issue.description, "review_action": issue.review_action,
        })

    component_rows: list[dict[str, str]] = []
    for (pid, oid, etype) in sorted(comp, key=lambda k: (k[0], k[1], EVENT_TYPES.index(k[2]))):
        item = comp[(pid, oid, etype)]
        component_rows.append({
            "payout_id": pid, "order_id": oid, "event_type": etype, "amount": money_str(item["amount"]),
            "event_count": str(item["count"]), "component_status": item["status"],
        })

    # ---------- 8. Summary (all money remains Decimal text) ----------
    def count_status(rows: list[dict[str, str]], key: str, value: str) -> int:
        return sum(1 for row in rows if row.get(key) == value)

    counts = {
        "orders_raw_rows": len(raw_orders),
        "orders_valid_unique": len(orders),
        "order_events_raw_rows": len(raw_events),
        "order_events_valid": len(valid_events),
        "payouts_raw_rows": len(raw_payouts),
        "payout_ids_total": len(all_payout_ids),
        "payouts_exact": count_status(payout_rows, "order_status", "MATCHED_EXACT"),
        "payouts_with_declared_rounding": count_status(payout_rows, "order_status", "MATCHED_WITH_ROUNDING"),
        "payouts_order_manual_review": count_status(payout_rows, "order_status", "MANUAL_REVIEW"),
        "payouts_bank_matched": count_status(payout_rows, "bank_status", "MATCHED"),
        "payouts_bank_unmatched": count_status(payout_rows, "bank_status", "UNMATCHED"),
        "payouts_bank_manual_review": count_status(payout_rows, "bank_status", "MANUAL_REVIEW"),
        "bank_deposits_raw_rows": len(raw_bank),
        "bank_ids_total": len(all_bank_ids),
        "bank_matched": count_status(bank_rows, "status", "MATCHED"),
        "bank_unmatched": count_status(bank_rows, "status", "UNMATCHED"),
        "bank_manual_review": count_status(bank_rows, "status", "MANUAL_REVIEW"),
        "rounding_applied_count": count_status(payout_rows, "order_status", "MATCHED_WITH_ROUNDING"),
        "exceptions_total": len(exception_rows),
    }
    amounts_dec: dict[str, dict[str, Decimal]] = {}
    for ev in valid_events:
        amounts_dec.setdefault(ev.currency, {"valid_events_net": Decimal(0), "payouts_total": Decimal(0), "bank_deposits_total": Decimal(0)})
        amounts_dec[ev.currency]["valid_events_net"] += ev.amount
    for payout in payouts.values():
        amounts_dec.setdefault(payout.currency, {"valid_events_net": Decimal(0), "payouts_total": Decimal(0), "bank_deposits_total": Decimal(0)})
        amounts_dec[payout.currency]["payouts_total"] += payout.amount
    for dep in bank_valid.values():
        amounts_dec.setdefault(dep.currency, {"valid_events_net": Decimal(0), "payouts_total": Decimal(0), "bank_deposits_total": Decimal(0)})
        amounts_dec[dep.currency]["bank_deposits_total"] += dep.amount
    amounts = {ccy: {key: money_str(val) for key, val in values.items()} for ccy, values in sorted(amounts_dec.items())}

    fully_reconciled = bool(payout_rows) and len(exception_rows) == 0 and all(
        row["order_status"] == "MATCHED_EXACT" and row["bank_status"] == "MATCHED" for row in payout_rows
    )

    summary: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "data_origin": "synthetic-fictional-demo-only",
        "fully_reconciled": fully_reconciled,
        "rules": {
            "rounding_tolerance": money_str(tolerance),
            "order_net": "sum of valid order_events amounts linked by payout_id; sale/reserve_release positive, fee/refund/chargeback/reserve_hold negative",
            "rounding_rule": "MATCHED_WITH_ROUNDING only when payout has a non-zero declared rounding_adjustment, payout_amount - order_net == rounding_adjustment, and abs(rounding_adjustment) <= rounding_tolerance; otherwise any difference is manual review",
            "bank_rule": "only a unique valid bank row whose bank_reference tokens contain exactly one valid payout_id is linked; date never enables matching, lag_days is shown only; amount/currency must match and value_date must not precede payout_date",
            "difference_sign": {"order_difference": "payout_amount - order_net", "bank_difference": "bank_amount - payout_amount"},
            "duplicate_rule": "all copies sharing a duplicated identifier are quarantined; never dedupe-and-sum; related payout is blocked for that layer",
            "invalid_bank_row_rule": "a nonempty bank row that fails validation and references a valid payout blocks that payout's bank layer (INVALID_BANK_ROW / BANK_PAYOUT_EVIDENCE_BLOCKED); unrelated payouts are not blocked",
            "money_contract": "fixed decimal tokens only: optional leading '-', ASCII digits, optional '.', no exponent/underscores/thousands separators; at most 15 integer digits and at most field max_places fractional digits (payout/bank amounts 2, events/rounding_adjustment/tolerance 4); arithmetic uses explicit Decimal precision 200",
            "payout_id_contract": PAYOUT_ID_PATTERN + " ; case-sensitive ASCII, valid ids are single bank-reference tokens; bank references must still match an exact standalone token",
            "date_contract": "YYYY-MM-DD only (regex [0-9]{4}-[0-9]{2}-[0-9]{2} plus calendar validity)",
            "csv_safety": "human-review CSV outputs prefix hazardous free text (leading =,+,-,@,tab,CR,LF or leading whitespace before one) with an apostrophe; numeric columns keep signed decimal formatting; summary.json keeps raw rule/count values; workbook text cells are literal inline strings",
            "row_refs": "1-based physical CSV starting line of each record, header is line 1; quoted fields may span physical lines",
            "fully_reconciled_definition": "at least one payout, zero exceptions, every payout order_status == MATCHED_EXACT and bank_status == MATCHED",
        },
        "counts": counts,
        "amounts_by_currency": amounts,
        "input_sha256": input_hashes,
    }
    return {
        "summary": summary,
        "payout_rows": payout_rows,
        "bank_rows": bank_rows,
        "exception_rows": exception_rows,
        "component_rows": component_rows,
    }


def reconcile(input_dir: Path, tolerance_override: str | None = None) -> dict[str, Any]:
    """Run reconciliation with explicit high Decimal precision so bounded fixed-decimal
    money tokens are added/subtracted/compared exactly (no silent context rounding)."""
    with localcontext() as ctx:
        ctx.prec = DECIMAL_PRECISION
        return _reconcile(input_dir, tolerance_override)


def build_summary_rows(summary: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    rows.append({"section": "verdict", "metric": "fully_reconciled", "value": "true" if summary["fully_reconciled"] else "false",
                 "note": "true 仅当至少 1 个 payout、零人工例外、全部订单层 MATCHED_EXACT 且银行层 MATCHED"})
    rows.append({"section": "rules", "metric": "rounding_tolerance", "value": summary["rules"]["rounding_tolerance"],
                 "note": "仅用于有声明且一致的舍入调整；不明小额差异不吸收"})
    notes = {
        "orders_raw_rows": "orders.csv 原始数据行数", "orders_valid_unique": "有效且唯一的订单主档数",
        "order_events_raw_rows": "order_events.csv 原始数据行数", "order_events_valid": "通过校验并进入计算的事件数",
        "payouts_raw_rows": "payouts.csv 原始数据行数", "payout_ids_total": "去重后的非空 payout_id 数（含被隔离主档）",
        "payouts_exact": "订单层状态 MATCHED_EXACT", "payouts_with_declared_rounding": "订单层状态 MATCHED_WITH_ROUNDING（差额可见）",
        "payouts_order_manual_review": "订单层状态 MANUAL_REVIEW", "payouts_bank_matched": "银行层状态 MATCHED",
        "payouts_bank_unmatched": "银行层状态 UNMATCHED", "payouts_bank_manual_review": "银行层状态 MANUAL_REVIEW",
        "bank_deposits_raw_rows": "bank_deposits.csv 原始数据行数", "bank_ids_total": "去重后的非空 bank_txn_id 数（含被隔离主档）",
        "bank_matched": "银行入账状态 MATCHED", "bank_unmatched": "银行入账状态 UNMATCHED（不猜归属）",
        "bank_manual_review": "银行入账状态 MANUAL_REVIEW", "rounding_applied_count": "已应用声明舍入的 payout 数",
        "exceptions_total": "exceptions.csv 数据行数（全部为人工复核事项）",
    }
    for key, value in summary["counts"].items():
        rows.append({"section": "counts", "metric": key, "value": str(value), "note": notes.get(key, "")})
    for currency, values in summary["amounts_by_currency"].items():
        for key, value in values.items():
            rows.append({"section": "amounts", "metric": f"{currency}.{key}", "value": value,
                         "note": "有效主档/事件的 Decimal 原币合计；存在例外时不代表已核平"})
    for name, digest in summary["input_sha256"].items():
        rows.append({"section": "input_sha256", "metric": name, "value": digest, "note": "输入快照 SHA-256"})
    return rows


def _normalize_xlsx_archive(path: Path) -> None:
    """Rewrite xlsx ZIP entries with fixed metadata timestamps; openpyxl otherwise stamps
    ZIP members with wall-clock time, which makes builds differ across 2-second boundaries."""
    import zipfile

    with zipfile.ZipFile(path, "r") as zin:
        entries = []
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename == "docProps/core.xml":
                # openpyxl overwrites dcterms:modified with wall-clock UTC during save; pin it.
                text = data.decode("utf-8")
                text = re.sub(r"(<dcterms:created[^>]*>)[^<]*(</dcterms:created>)", r"\g<1>2026-01-01T00:00:00Z\g<2>", text)
                text = re.sub(r"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)", r"\g<1>2026-01-01T00:00:00Z\g<2>", text)
                data = text.encode("utf-8")
            entries.append((info.filename, data, info.compress_type))
    normalized = path.with_name(path.name + ".norm")
    try:
        with zipfile.ZipFile(normalized, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name, data, compress_type in entries:
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = compress_type
                info.external_attr = 0o600 << 16
                zout.writestr(info, data)
        os.replace(normalized, path)
    except BaseException:
        try:
            normalized.unlink()
        except OSError:
            pass
        raise


def write_workbook(path: Path, summary: dict[str, Any], payout_rows: list[dict[str, str]],                   bank_rows: list[dict[str, str]], exception_rows: list[dict[str, str]],
                   component_rows: list[dict[str, str]]) -> None:
    """Optional xlsx presentation layer. CSV/JSON are canonical; cells are value snapshots, not formulas."""
    from datetime import datetime
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    navy = "17365D"
    light = "DCE6F1"
    white = "FFFFFF"
    font_title = Font(name="Arial", size=14, bold=True, color=white)
    font_sub = Font(name="Arial", size=10, italic=True, color="7F0000")
    font_h = Font(name="Arial", size=10, bold=True, color=white)
    font_body = Font(name="Arial", size=10, color="1F1F1F")
    fill_navy = PatternFill("solid", fgColor=navy)
    fill_light = PatternFill("solid", fgColor=light)
    fill_red_notice = PatternFill("solid", fgColor="FFF2CC")
    thin = Side(style="thin", color="B7C9D6")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws.merge_cells("A1:D1")
    ws["A1"] = "Tideweaver Studio | Synthetic Recon QA Summary"
    ws["A1"].data_type = "s"
    ws["A1"].font = font_title
    ws["A1"].fill = fill_navy
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28
    ws.merge_cells("A2:D2")
    ws["A2"] = "合成虚构数据 QA 样张，不构成会计、审计或税务意见；与任何支付/电商/会计平台无集成。CSV/JSON 为精确结果，xlsx 仅为显示快照。"
    ws["A2"].data_type = "s"
    ws["A2"].font = font_sub
    ws["A2"].fill = fill_red_notice
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[2].height = 32

    for col, label in enumerate(("Section", "Metric", "Value", "Note"), start=1):
        cell = ws.cell(row=4, column=col, value=label)
        cell.data_type = "s"
        cell.font = font_h
        cell.fill = fill_navy
        cell.border = border
        cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[4].height = 20
    summary_rows = build_summary_rows(summary)
    for r_idx, item in enumerate(summary_rows, start=5):
        for c_idx, key in enumerate(("section", "metric", "value", "note"), start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=item[key])
            cell.data_type = "s"  # summary cells are text snapshots; never let '=' become a formula
            cell.font = font_body
            cell.border = border
            cell.alignment = Alignment(vertical="top", wrap_text=(key == "note"))
            if r_idx % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F2F6FA")
        if item["metric"] in ("fully_reconciled", "rounding_tolerance"):
            ws.cell(row=r_idx, column=3).font = Font(name="Arial", size=10, bold=True, color="7F0000")
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 46
    ws.column_dimensions["C"].width = 66
    ws.column_dimensions["D"].width = 72

    notes_start = 5 + len(summary_rows) + 1
    notes_title = ws.cell(row=notes_start, column=1, value="Review notes")
    notes_title.data_type = "s"
    notes_title.font = Font(name="Arial", size=11, bold=True, color=navy)
    review_notes = [
        "1. Synthetic fictional data only. No real customers, individuals, bank accounts or third-party marks were used.",
        "2. Order net = sum of valid signed order_events linked by payout_id. Fees/refunds/chargebacks/reserve_hold are negative; sale/reserve_release are positive.",
        "3. MATCHED_EXACT = payout equals order net. MATCHED_WITH_ROUNDING requires a declared adjustment equal to the difference and within rounding_tolerance; both difference and adjustment stay visible.",
        "4. MANUAL_REVIEW / UNMATCHED rows are not resolved automatically. Unknown, missing, duplicate or invalid evidence (including an invalid bank row that references a valid payout) blocks the affected layer; bank deposits with no/unknown reference are never guessed by amount or date.",
        "5. Bank matching uses a unique valid bank row whose bank_reference contains exactly one valid payout_id token. payout_id must match ^[A-Z][A-Z0-9]{0,11}[-_](?=[A-Z0-9]*[0-9])[A-Z0-9]{3,24}$ (ASCII uppercase; pure numeric/short generic tokens rejected). Cross-day receipt is allowed and lag_days is shown; matched bank rows require same currency, equal amount and value_date not earlier than payout_date.",
        "6. CSV/JSON outputs are canonical exact Decimal-string results. CSV is human-review output: hazardous free-text values are visually prefixed with an apostrophe for spreadsheet safety; summary.json keeps raw values. Workbook text cells are forced to literal inline strings (no formulas, no macros); numeric cells are float formatting only and must not be used to re-compute reconciliation.",
        "7. row_refs is the 1-based physical CSV starting line of each record (header is line 1; quoted fields may span physical lines). Order_Components lists only unisolated valid events; quarantined/rejected evidence is traced in Exceptions.",
    ]
    for offset, text in enumerate(review_notes, start=1):
        row = notes_start + offset
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=4)
        cell = ws.cell(row=row, column=1, value=text)
        cell.data_type = "s"
        cell.font = font_body
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 30

    status_fill = {
        "MATCHED": "C6EFCE", "MATCHED_EXACT": "C6EFCE",
        "MATCHED_WITH_ROUNDING": "FFEB9C",
        "MANUAL_REVIEW": "FFC7CE", "UNMATCHED": "FFD8A8",
        "used_in_order_reconciliation": "C6EFCE", "partial_excluded_from_match": "FFEB9C",
    }
    status_font = {
        "MATCHED": "006100", "MATCHED_EXACT": "006100",
        "MATCHED_WITH_ROUNDING": "7F6000",
        "MANUAL_REVIEW": "9C0006", "UNMATCHED": "7F3F00",
        "used_in_order_reconciliation": "006100", "partial_excluded_from_match": "7F6000",
    }
    amount_fmt = '#,##0.0000;[Red](#,##0.0000);"-"'
    cents_fmt = '#,##0.00;[Red](#,##0.00);"-"'
    adj_fmt = '0.0000;[Red]-0.0000;0.0000'

    def add_sheet(title: str, columns: list[tuple[str, str, int]], rows: list[dict[str, str]], *, amount_cols: set[str] | None = None,
                  cents_cols: set[str] | None = None, adj_cols: set[str] | None = None, int_cols: set[str] | None = None,
                  status_cols: set[str] | None = None, wrap_cols: set[str] | None = None) -> None:
        amount_cols = amount_cols or set(); cents_cols = cents_cols or set(); adj_cols = adj_cols or set()
        int_cols = int_cols or set(); status_cols = status_cols or set(); wrap_cols = wrap_cols or set()
        sheet = wb.create_sheet(title)
        sheet.sheet_view.showGridLines = False
        for c_idx, (_key, label, width) in enumerate(columns, start=1):
            cell = sheet.cell(row=1, column=c_idx, value=label)
            cell.data_type = "s"
            cell.font = font_h
            cell.fill = fill_navy
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            cell.border = border
            sheet.column_dimensions[get_column_letter(c_idx)].width = width
        sheet.row_dimensions[1].height = 30
        for r_idx, row in enumerate(rows, start=2):
            for c_idx, (key, _label, _width) in enumerate(columns, start=1):
                raw = row.get(key, "")
                value: Any
                if raw in (None, ""):
                    value = None
                elif key in amount_cols or key in cents_cols or key in adj_cols:
                    value = float(Decimal(str(raw)))
                elif key in int_cols:
                    value = int(raw)
                else:
                    value = raw
                cell = sheet.cell(row=r_idx, column=c_idx, value=value)
                if isinstance(value, str):
                    # openpyxl auto-treats a leading '=' as a formula; force every text value to
                    # a literal inline string so external free text is never evaluated. Exact text
                    # is retained (no apostrophe added in xlsx).
                    cell.data_type = "s"
                cell.font = font_body
                cell.border = border
                cell.alignment = Alignment(vertical="top", wrap_text=(key in wrap_cols))
                if key in amount_cols:
                    cell.number_format = amount_fmt
                elif key in cents_cols:
                    cell.number_format = cents_fmt
                elif key in adj_cols:
                    cell.number_format = adj_fmt
                elif key in int_cols:
                    cell.number_format = "0"
                if key in status_cols and isinstance(raw, str) and raw in status_fill:
                    cell.fill = PatternFill("solid", fgColor=status_fill[raw])
                    cell.font = Font(name="Arial", size=10, bold=True, color=status_font[raw])
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{max(1, len(rows) + 1)}"
        if title == "Summary":
            pass

    payout_cols = [(c, c, 13) for c in PAYOUT_COLUMNS]
    width_overrides = {"payout_id": 10, "batch_id": 8, "payout_date": 12, "currency": 8, "order_status": 24, "bank_status": 15,
                       "bank_txn_id": 12, "event_ids": 34, "detail": 92, "bank_value_date": 13}
    payout_cols = [(k, k, width_overrides.get(k, w)) for k, _l, w in payout_cols]
    add_sheet("Payout_Recon", payout_cols, payout_rows,
              amount_cols={"payout_amount", "order_net", "order_difference", "bank_amount", "bank_difference"},
              adj_cols={"order_rounding_adjustment"}, int_cols={"bank_lag_days"},
              status_cols={"order_status", "bank_status"}, wrap_cols={"detail", "event_ids"})

    width_overrides = {"bank_txn_id": 13, "value_date": 12, "currency": 8, "referenced_payout_id": 20, "payout_date": 12,
                       "bank_reference": 34, "detail": 80}
    bank_cols = [(k, k, width_overrides.get(k, 14)) for k, _l, _w in [(c, c, 14) for c in BANK_COLUMNS]]
    add_sheet("Bank_Matches", bank_cols, bank_rows, cents_cols={"bank_amount", "payout_amount", "difference"},
              int_cols={"lag_days"}, status_cols={"status"}, wrap_cols={"bank_reference", "detail"})

    width_overrides = {"payout_id": 11, "order_id": 11, "event_type": 17, "amount": 14, "event_count": 12, "component_status": 31}
    exc_cols = [(k, k, {"exception_id": 12, "layer": 8, "code": 34, "severity": 14, "record_id": 12, "related_id": 18,
                        "row_refs": 10, "currency": 8, "expected_amount": 14, "actual_amount": 14, "difference": 12,
                        "description": 78, "review_action": 64}.get(k, 14)) for k in EXCEPTION_COLUMNS]
    add_sheet("Exceptions", exc_cols, exception_rows, amount_cols={"expected_amount", "actual_amount", "difference"},
              wrap_cols={"description", "review_action", "code", "related_id", "row_refs"})

    comp_cols = [(k, k, width_overrides.get(k, 14)) for k in COMPONENT_COLUMNS]
    add_sheet("Order_Components", comp_cols, component_rows, amount_cols={"amount"}, int_cols={"event_count"},
              status_cols={"component_status"})

    # Fixed document timestamps keep repeated builds byte-identical; no wall-clock data enters outputs.
    wb.properties.created = datetime(2026, 1, 1, 0, 0, 0)
    wb.properties.modified = datetime(2026, 1, 1, 0, 0, 0)
    wb.properties.creator = "recon_qa_demo"
    wb.properties.title = "Tideweaver Studio synthetic reconciliation QA"
    wb.properties.subject = "Synthetic reconciliation QA sample; not accounting advice"
    wb.properties.description = "CSV/JSON are canonical; workbook is a display snapshot."
    wb.save(path)
    _normalize_xlsx_archive(Path(path))


def _require_openpyxl() -> None:
    try:
        import openpyxl  # noqa: F401
    except ImportError as exc:
        raise RuntimeError("openpyxl 不可用；未写入任何新文件。请加 --no-xlsx 仅生成 CSV/JSON，或安装 openpyxl 后重试。") from exc


def run_recon(input_dir: str | Path, output_dir: str | Path, tolerance: str | None = None, with_xlsx: bool = True) -> dict[str, Any]:
    """Run reconciliation and write outputs. Returns in-memory result for tests.

    - Reconciles and validates everything in memory before touching the output directory.
    - When xlsx is requested, preflights openpyxl before writing any file so a missing
      optional dependency never leaves mixed new CSV/JSON with an old workbook.
    - When xlsx is not requested, removes the tool-owned stale recon_qa_demo.xlsx if present.
    - Writes the workbook to a temporary path and atomically replaces the final artifact.
    """
    result = reconcile(Path(input_dir), tolerance_override=tolerance)
    if with_xlsx:
        _require_openpyxl()
    out = Path(output_dir)
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OSError(f"无法创建/使用输出目录 {out}: {exc}") from exc
    if not with_xlsx:
        # Tool-owned stale artifact from an earlier xlsx run: remove it before writing new CSVs.
        try:
            (out / XLSX_NAME).unlink()
        except FileNotFoundError:
            pass
    summary = result["summary"]
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    write_csv_file(out / "summary.csv", ["section", "metric", "value", "note"], build_summary_rows(summary), NUMERIC_CSV_COLUMNS["summary.csv"])
    write_csv_file(out / "payout_reconciliation.csv", PAYOUT_COLUMNS, result["payout_rows"], NUMERIC_CSV_COLUMNS["payout_reconciliation.csv"])
    write_csv_file(out / "bank_matches.csv", BANK_COLUMNS, result["bank_rows"], NUMERIC_CSV_COLUMNS["bank_matches.csv"])
    write_csv_file(out / "exceptions.csv", EXCEPTION_COLUMNS, result["exception_rows"], NUMERIC_CSV_COLUMNS["exceptions.csv"])
    write_csv_file(out / "order_components.csv", COMPONENT_COLUMNS, result["component_rows"], NUMERIC_CSV_COLUMNS["order_components.csv"])
    if with_xlsx:
        final_xlsx = out / XLSX_NAME
        tmp_xlsx = out / (XLSX_NAME + ".tmp")
        try:
            write_workbook(tmp_xlsx, summary, result["payout_rows"], result["bank_rows"],
                           result["exception_rows"], result["component_rows"])
            os.replace(tmp_xlsx, final_xlsx)
        except ImportError as exc:
            try:
                tmp_xlsx.unlink()
            except OSError:
                pass
            raise RuntimeError("openpyxl 不可用；请加 --no-xlsx 仅生成 CSV/JSON，或安装 openpyxl 后重试。") from exc
        except BaseException:
            try:
                tmp_xlsx.unlink()
            except OSError:
                pass
            raise
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tideweaver Studio 合成数据对账 QA（本地、确定性、Decimal）")
    parser.add_argument("input_dir", help="含 orders.csv / order_events.csv / payouts.csv / bank_deposits.csv / config.json 的目录")
    parser.add_argument("output_dir", help="输出目录（仅写入本目录）")
    parser.add_argument("--tolerance", default=None, help="覆盖 config.json 的舍入容差（例如 0.01；不得为负；固定十进制、最多 15 位整数与 4 位小数）")
    parser.add_argument("--no-xlsx", action="store_true", help="只写 6 个 CSV/JSON，不写 xlsx（不需要 openpyxl），并移除本工具旧的工作簿")
    args = parser.parse_args(argv)
    try:
        result = run_recon(args.input_dir, args.output_dir, tolerance=args.tolerance, with_xlsx=not args.no_xlsx)
    except (InputError, RuntimeError, OSError, ValueError, TypeError) as exc:
        message = str(exc) or exc.__class__.__name__
        print(f"ERROR: {message}", file=sys.stderr)
        return 2
    s = result["summary"]
    c = s["counts"]
    print(f"fully_reconciled={str(s['fully_reconciled']).lower()} "
          f"payouts={c['payout_ids_total']} exact={c['payouts_exact']} rounding={c['payouts_with_declared_rounding']} "
          f"order_manual={c['payouts_order_manual_review']} bank_matched={c['payouts_bank_matched']} "
          f"bank_unmatched={c['payouts_bank_unmatched']} bank_manual={c['payouts_bank_manual_review']} "
          f"bank_rows_matched={c['bank_matched']} bank_rows_manual={c['bank_manual_review']} "
          f"exceptions={c['exceptions_total']}")
    for ccy, vals in s["amounts_by_currency"].items():
        print(f"{ccy}: valid_events_net={vals['valid_events_net']} payouts_total={vals['payouts_total']} bank_deposits_total={vals['bank_deposits_total']}")
    produced = list(CANONICAL_OUTPUT_FILES)
    if not args.no_xlsx:
        produced.append(XLSX_NAME)
    print("outputs: " + ", ".join(sorted(produced)))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
