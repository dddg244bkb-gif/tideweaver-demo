# Lead Pre-Delivery QA — synthetic portfolio sample

A small, local, deterministic QA helper for a CSV, TSV, or XLSX export of B2B lead rows that the client has **already manually approved and researched**. It checks only for a few explicit formatting, duplication, and internal-conflict exceptions so a human can review them before delivery.

This is a synthetic technical portfolio sample prepared in the context of Tideweaver Studio, an independent AI-assisted technical studio, proposing a tiny fixed-scope script. The commercial context discussed is USD 75-125 for that scope; that is context, not an invoice, a realized fee, or a promise of outcomes. This repository contains no client data, no client delivery, and no revenue. It is not legal advice and not a compliance certification.

## What this is

- A local command-line Python script (one main module) plus a configurable rules JSON, synthetic inputs, generated report artifacts, and an automated test suite.
- A pre-delivery exception lister: it opens the input read-only, preserves original row numbers and keeps original raw values for review, and never changes the source file or workbook. Human-review CSV exports apply a documented leading-apostrophe display neutralization to spreadsheet-dangerous text cells.
- A deliberately narrow ruleset: six rules with explicit codes and configurable defaults. Findings point a human to something to inspect; the script does not decide whether a lead is good.
- A sample of what a small, auditable QA utility can look like: no network, no hidden data source, no model calls, deterministic CSV/JSON output, and an optional annotated XLSX view.

## What it does NOT do

- No scraping, enrichment, API calls, network access, external lookups, or third-party data merges.
- No inference of intent, BANT, seniority, budget, or buying likelihood; no scoring, ranking, segmentation, or prediction.
- No mailbox existence, deliverability, DNS, SMTP, spam-trap, catch-all, or "valid email" checks. Email syntax is only a conservative local formatting screen.
- No automatic approval, rejection, deletion, correction, normalization-back-to-source, HQL qualification, or CRM write-back. The client's prior manual approval/research is outside this tool.
- No guarantee that a "clean" row is real, contactable, accurate, complete, lawful, consented, or deliverable.
- No compliance certification, legal advice, or privacy-law assessment. See the privacy note below.
- No fuzzy or external identity resolution. Duplicate detection is limited to the configured keys described here.
- No visual inspection in desktop Excel or LibreOffice is performed by the project. Workbook styling has only been checked programmatically (see Limitations).

## Quickstart

Run from this sample directory. Requirements: Python 3.13+ (tested on 3.13.14). CSV/TSV support and all CSV/JSON reports use only the Python standard library. Optional XLSX input and the optional annotated workbook require `openpyxl` 3.1.5.

```bash
# 1. Clean synthetic run: zero findings under the sample rules
python lead_preqa.py --input sample_data/clean_leads.csv --rules sample_data/rules.json --out-dir outputs/clean --workbook outputs/clean/findings.xlsx

# 2. Demo synthetic run: deliberate exceptions for human review
python lead_preqa.py --input sample_data/demo_leads.csv --rules sample_data/rules.json --out-dir outputs/demo --workbook outputs/demo/findings.xlsx

# 3. Automated checks
python -m unittest discover -s tests -v
```

CLI options:

| Option | Required | Meaning |
|---|---|---|
| `--input PATH` | yes | Input `.csv`, `.tsv`, or `.xlsx` file, opened read-only. |
| `--rules PATH` | yes | Rules JSON file, opened read-only. |
| `--out-dir DIR` | yes | Directory receiving `exceptions.csv`, `summary.json`, and `summary.csv`. |
| `--workbook PATH` | no | Optional annotated `.xlsx` report path. Omit it to avoid the openpyxl dependency. |
| `--sheet NAME` | no | Worksheet name for `.xlsx` input; default is the active worksheet. Using it with CSV/TSV is an error. |

Exit code `0` means the run completed and reports were written. Controlled input, rules, or output errors print `error: ...` to stderr and exit `2`; validation errors are raised before output directories are created. The input, rules file, and output targets are checked for path collisions before writing, so the tool refuses to overwrite an input or rules file. Use `python lead_preqa.py --help` for the argument summary.

Actual executions are recorded in [outputs/sample_run.txt](outputs/sample_run.txt) and [outputs/test_run.txt](outputs/test_run.txt).

## Input formats, headers, and row numbers

- **CSV**: comma-delimited UTF-8 text, optional UTF-8 BOM. Quoted fields, doubled quotes, embedded commas, and embedded newlines are handled by Python's CSV parser in strict mode.
- **TSV**: tab-delimited UTF-8 text, optional UTF-8 BOM, with the same quoting rules. Embedded tabs/newlines inside quoted cells stay in that cell.
- **XLSX**: first worksheet row is the header; the active worksheet is used unless `--sheet` is given. Read with openpyxl in `read_only=True, data_only=True` mode; cached formula results are used, not formula evaluation. Cells are converted to text for checking/reporting (blank to empty string in memory and in CSV/JSON reports, numbers/dates/bools to string forms). A blank cell in the generated review workbook is displayed blank and read back by openpyxl as `None`. Input formulas and cell formatting are not modified or evaluated by this script.

The first parsed record (or worksheet row 1) is the header. Header cells are trimmed; matching against rules JSON is exact and case-sensitive. Duplicate header names, empty header names, an empty header row, and data rows with more non-empty cells than header columns are errors. Every column referenced by the rules JSON must exist; missing columns fail closed with the missing names listed. Extra columns are allowed and are not validated. For XLSX, non-empty cells beyond the header width trigger the same extra-cell error.

Completely blank data rows are skipped. Row numbers refer to the original source location:

- **CSV/TSV**: the header counts as row 1; subsequent parsed records advance the row number by one, including skipped blank records. A newline inside a quoted field stays within the same logical row, matching how spreadsheet import treats one CSV record as one row.
- **XLSX**: actual 1-based worksheet row numbers, including any blank rows between data rows.

A file with zero bytes, whitespace only, only a BOM, an empty header, or a header with no non-empty data rows is rejected with exit code 2. The tool does not guess at encoding or silently create missing columns.

## Rules JSON

The sample configuration is [sample_data/rules.json](sample_data/rules.json):

```json
{
  "ruleset_name": "tideweaver-lead-preaq-sample",
  "ruleset_version": "1.0.0",
  "record_id_field": "record_id",
  "required_fields": ["record_id", "full_name", "company", "email"],
  "email_fields": ["email"],
  "conflict_fields": ["email", "company", "phone"],
  "phone_fields": ["phone"],
  "severities": {
    "RECORD_ID_DUPLICATE": "high",
    "FIELD_CONFLICT": "high",
    "REQUIRED_FIELD_MISSING": "high",
    "EMAIL_SYNTAX": "medium",
    "EMAIL_DUPLICATE": "medium",
    "PHONE_FORMAT_VARIANT": "low"
  }
}
```

- `ruleset_name` and `ruleset_version` are metadata repeated in reports.
- `record_id_field` names the configured stable record ID column. It must also appear in `required_fields`.
- `required_fields` lists columns checked for missing/blank values. Must be non-empty.
- `email_fields` lists fields receiving both the syntax screen and cross-row duplicate-email check. Use an empty array to disable both.
- `conflict_fields` lists non-empty fields compared among rows sharing the same non-empty normalized record ID. Use an empty array to disable conflicts.
- `phone_fields` lists fields receiving the low-severity formatting-variant check. Use an empty array to disable it.
- `severities` must map exactly the six supported codes to `high`, `medium`, or `low`. Changing a value changes the severity written to reports and the severity counts.
- Field lists must contain unique non-empty strings. Unknown or missing top-level keys are errors, as are wrong JSON types. All referenced fields must exist in the input header.

## Normalization and rule details

All normalization is **for comparisons and checks only**. Raw values stay untouched in the input. In-memory findings, `summary.json`, and the XLSX `Input_Review` sheet retain the original strings; human-review CSV exports add a leading apostrophe only to spreadsheet-dangerous text cells for display (see "CSV display safety and raw-value retention" under Outputs).

- **Text normalization** (`normalize_text`): Unicode NFKC, trim outer whitespace, then collapse every internal Unicode whitespace run to one ASCII space. Case, accents, and punctuation are otherwise preserved. Thus full-width characters can compare equal to ASCII forms, and `"  Northwind   Components  "` compares equal to `"Northwind Components"`, while `Northwind` and `northwind` do not.
- **Record IDs**: a record ID is compared case-sensitively after text normalization. "Duplicate" here means equality under that normalization, with no fuzzy matching, prefix handling, or external identity store. IDs differing only in letter case are treated as different IDs and are not grouped for conflicts. Rows with an empty normalized ID are reported as missing if `record_id_field` is required, and are never grouped as duplicates or conflicts.
- **Email syntax** (`EMAIL_SYNTAX`): applied only to non-empty normalized values in `email_fields`. The check is a narrow ASCII dot-atom screen: exactly one `@`; local part 1-64 characters using letters, digits, and the ASCII dot-atom special characters, without leading/trailing/consecutive dots; domain up to 253 characters with valid labels; at least two labels; final label 2-63 ASCII letters; total length at most 254. Quoted local parts, internationalized addresses, domain literals, and other unusual but legal forms are flagged for human review rather than declared invalid. This is **not** an RFC-validity verdict and says nothing about whether a mailbox exists or accepts mail. Empty/whitespace-only emails are not also emitted as `EMAIL_SYNTAX`: if email is in `required_fields` they are reported once as `REQUIRED_FIELD_MISSING`.
- **Email duplicate key** (`EMAIL_DUPLICATE`): only non-empty values with exactly one `@` and non-empty local and domain parts get a key. The key is normalized local part + `@` + lowercased normalized domain. Outer whitespace and domain letter case are ignored for the key; **local-part case is preserved and never silently lowercased**. So `"  June.Alder@Example.com  "` and `"June.Alder@example.com"` share a key, while `"June.Alder@example.com"` and `"june.alder@example.com"` do not. The duplicate check is within each configured email field separately. Sharing a company domain is not a duplicate; the full normalized email key must match. Values with multiple `@` or an empty side are skipped for duplicate comparison.
- **Required field missing** (`REQUIRED_FIELD_MISSING`): the normalized cell is empty. Whitespace-only values qualify, including Unicode whitespace normalized away by NFKC. The raw value is kept in the report.
- **Field conflict** (`FIELD_CONFLICT`): for each non-empty normalized record-ID group and each field in `conflict_fields`, compare non-empty field values. If two or more distinct normalized values exist, emit one finding listing the rows that carry non-empty values and the distinct raw values. Blank cells are missing-field candidates, not conflict evidence. Email fields use the email comparison key, so domain-case differences are not conflicts; local-part case differences are conflicts because local-part case is preserved. Other fields, including phone, use text normalization, so case and punctuation differences count as different values. No value is selected, majority-voted, or corrected.
- **Phone formatting variant** (`PHONE_FORMAT_VARIANT`): within each field in `phone_fields`, group non-empty values by their ASCII digit sequence after NFKC. If a group of two or more rows has more than one distinct normalized surface format (for example `+1 555 010 0110` and `+1-555-010-0110`), emit one low-severity formatting finding. This is not a phone validity, country-code, or SMS/WhatsApp check; identical formats are not flagged and different digit sequences are not compared.

Findings can overlap by design: for example, the same repeated ID with the same email triggers both `RECORD_ID_DUPLICATE` and `EMAIL_DUPLICATE`, while conflicting company/phone values on that repeated ID also trigger `FIELD_CONFLICT`. The demo shows these overlaps explicitly.

## Finding code table

| Code | Default severity (sample rules) | Scope | Trigger and meaning |
|---|---|---|---|
| `RECORD_ID_DUPLICATE` | high | one non-empty normalized record ID | Same case-sensitive normalized record ID appears on more than one row. Group finding covering all rows in the group. |
| `FIELD_CONFLICT` | high | one record ID × one configured conflict field | Rows sharing that record ID carry two or more distinct non-empty normalized values for the field. Group finding; blanks excluded. No correctness decision is made. |
| `REQUIRED_FIELD_MISSING` | high | one row × one required field | Normalized value is empty, including whitespace-only. Empty email is reported here only, not double-counted as syntax. |
| `EMAIL_SYNTAX` | medium | one row × one configured email field | Non-empty value falls outside the narrow ASCII email formatting screen. Review flag only; no RFC-validity or deliverability claim. |
| `EMAIL_DUPLICATE` | medium | one email field × one comparison key | Two or more rows in the same email field share the normalized email key; domain case and outer whitespace ignored, local-part case preserved. Group finding. |
| `PHONE_FORMAT_VARIANT` | low | one phone field × one digit sequence | Two or more rows share the same digit sequence but use different surface formatting. Formatting note only; not phone validation. |

## Outputs, columns, and determinism

Each successful run writes to `--out-dir`:

```text
exceptions.csv    # one row per finding, UTF-8, LF newlines, header always present
summary.json      # machine-readable metrics, hashes, configured metadata, clean definition
summary.csv      # two-column long form: metric,value
```

If `--workbook PATH` is supplied, an annotated `findings.xlsx` is written there as well. The repository's generated outputs are:

```text
outputs/
  clean/exceptions.csv
  clean/summary.json
  clean/summary.csv
  clean/findings.xlsx
  demo/exceptions.csv
  demo/summary.json
  demo/summary.csv
  demo/findings.xlsx
  sample_run.txt
  test_run.txt
```

**`exceptions.csv` columns** (fixed order):

| Column | Meaning |
|---|---|
| `code` | Rule code from the table above. |
| `severity` | Configured severity for that run (`high`, `medium`, or `low`). |
| `record_id` | Normalized record ID(s) for involved rows in first-seen row order, unique, joined with `" | "`. Empty when the rows have no non-empty ID. CSV display neutralization applies if the cell starts dangerously (for example with `=` or `+`). |
| `row_numbers` | Original row numbers, ascending, semicolon-separated, e.g. `"7;8"`. |
| `field` | Configured input column name to which the finding applies. CSV display neutralization applies if the configured column name starts dangerously. |
| `raw_value` | Original cell text for a single-row finding. For grouped findings, distinct original values in first-seen row order joined with `" | "`. Leading/trailing whitespace and newlines are preserved and CSV-quoted as needed; an empty required cell yields an empty string. Original values are kept in memory and in the XLSX report. In `exceptions.csv`, a leading apostrophe is added for display only when the text could be interpreted as a spreadsheet formula; for example, phone raw values starting with `+` appear as `'+1 ...`. |
| `message` | Human-readable explanation, including what the rule does and does not claim. In `exceptions.csv` it passes through the same display neutralization if it ever begins with a dangerous character. |

For grouped findings, `row_numbers` lists every involved row, while `raw_value` deduplicates identical originals; use `row_numbers` with the source file to see each row's own value. A literal `" | "` inside a raw field is ambiguous in the flattened display; the source rows remain the authority.

**`summary.json`** contains, in fixed key order: `ruleset_name`, `ruleset_version`, `input_file` (basename only), `input_sheet` (`null` for CSV/TSV), `input_sha256`, `ruleset_sha256`, `total_data_rows`, `rows_with_findings`, `clean_rows_no_findings`, `finding_count`, `finding_counts_by_code` (all six codes, including zeros, in rule order), `severity_counts` (`high`, `medium`, `low`), and `clean_definition`. Hashes are SHA-256 of the raw input bytes and raw rules-file bytes. JSON string values are never display-neutralized, so configured metadata and file/sheet names remain exact.

**`summary.csv`** has header `metric,value`. It repeats scalar metrics, `severity_high`/`severity_medium`/`severity_low`, and `code_<CODE>` for all six codes. Text values from configuration or input metadata (for example `ruleset_name` or `input_file`) pass through the same CSV display neutralization described below. Count metrics are written as plain JSON integers and are never apostrophe-prefixed.

**Optional annotated workbook** (`--workbook`):

- `Summary`: rule set/version, hashes, input basename/sheet, row and finding counts, severity/code counts, the clean-definition text, and scope notes.
- `Exceptions`: the same seven columns as `exceptions.csv`, header styling, frozen header, autofilter, and severity fill colors (high red, medium amber, low blue). It shows the original `record_id`, `field`, `raw_value`, and `message` strings as literal text cells without the CSV display apostrophe.
- `Input_Review`: a read-only report-copy of every data row with `source_row`, the original header columns and raw values, `finding_count`, `finding_codes`, and `finding_severities`. Every header name, raw value, and derived annotation is written as literal text. Rows with findings receive a fill for the worst severity among their findings. This sheet never writes back to the input workbook.
- **Literal text, never executable:** Every text cell in the generated workbook — including untrusted input header names (in `Input_Review`), raw data values, finding fields/messages, fixed headers, and derived summary or metadata text such as `ruleset_name`, `ruleset_version`, or the input filename — is written through one literal-string writer and explicitly marked as string data (`data_type="s"`). Raw strings are stored literally and never become formulas, even when they start with `=`, `+`, `-`, `@`, tab, or CR; the CSV display apostrophe is not added to workbook cells. The generated workbook contains no formula cells and no formula `<f>` XML. Excel export safety relies on this programmatic text-cell handling, not on visual inspection in a spreadsheet application. Text Excel cannot store (XML-invalid control characters, or strings longer than 32,767 characters) makes `--workbook` fail with a controlled `InputError` (CLI exit code 2, no raw traceback) before any outputs are written; runs without `--workbook` do not apply Excel cell limits. See Limitations.

**CSV display safety and raw-value retention**: `exceptions.csv` and `summary.csv` are human-review exports, so every text cell passes through `neutralize_csv_text` before writing. If a non-empty string begins with `=`, `+`, `-`, or `@` (optionally after leading whitespace, including Unicode whitespace), a single ASCII apostrophe `'` is prepended. The same happens when the leading whitespace contains tab, CR, LF, FF, or VT, because spreadsheet importers may trim or split on those characters. For example, `=1+1` is written as `'=1+1`, and `+1 555 010 0108 | +1 555 010 0109` as `'+1 555 010 0108 | +1 555 010 0109`. Safe ordinary text, ordinary leading spaces before safe text, and empty cells are left unchanged. This is a display-only mitigation for CSV formula injection when the CSV is opened in a spreadsheet; it does not change finding logic, values used for comparisons, counts, ordering, or hashes.

The exact original strings remain available in the read-only source file, in `summary.json` metadata, in the in-memory report, and as literal text cells in the generated XLSX (`Summary`, `Exceptions`, and `Input_Review`). CSV display neutralization still applies only to `exceptions.csv` and `summary.csv`; it is not weakened or replaced by the workbook handling. `summary.csv` also neutralizes string metadata such as `ruleset_name`, `ruleset_version`, `input_file`, and `input_sheet`, while numeric metrics stay unprefixed numbers. If exact raw metadata is needed, read `summary.json` or the rules/input files rather than the human-review CSV rendering.

**Determinism and ordering**: no timestamps are written to CSV/JSON. Findings are sorted by the lowest source row number, then the field's position in the input header, then rule order (`RECORD_ID_DUPLICATE`, `FIELD_CONFLICT`, `REQUIRED_FIELD_MISSING`, `EMAIL_SYNTAX`, `EMAIL_DUPLICATE`, `PHONE_FORMAT_VARIANT`), then the full row tuple and raw value. Summary keys/counts use fixed order. CSV display neutralization is a pure deterministic function. The workbook uses fixed metadata dates and fixed zip entry timestamps; reruns in the same Python/openpyxl/zlib environment were byte-identical for CSV, JSON, and XLSX in the tests. Different library versions can of course produce different workbook bytes or formatting capabilities. Report text never includes the absolute input path, only the basename.

## Synthetic inputs, rules, and outputs

All data here is invented for the sample. Emails use reserved fictitious domains only (`example.com`, `.test`, `.invalid`); phone numbers use the fictional NANP `555-0100`-`555-0199` range; names, companies, and notes are made up. No real prospect, client, or personal data is used, deliberately or by resemblance.

| File | Purpose |
|---|---|
| [sample_data/rules.json](sample_data/rules.json) | Six explicit rules with sample default severities; SHA-256 appears in summaries. |
| [sample_data/clean_leads.csv](sample_data/clean_leads.csv) | 6 synthetic rows; 0 findings under the sample rules. Rows 3 and 4 intentionally share `blueharbor.test` while having different full email addresses, showing that shared domains are not deduplicated. |
| [sample_data/demo_leads.csv](sample_data/demo_leads.csv) | 14 deliberately constructed synthetic rows covering every code, with 11 findings across 11 rows and 3 untouched clean control rows. |
| [outputs/clean/](outputs/clean/) | Generated clean report: zero findings; `findings.xlsx` included. |
| [outputs/demo/](outputs/demo/) | Generated demo report: 11 findings; `findings.xlsx` included. |
| [outputs/sample_run.txt](outputs/sample_run.txt) | Actual shell capture of both sample commands and exit codes. |
| [outputs/test_run.txt](outputs/test_run.txt) | Actual shell capture of the unittest command. |

### Clean run result

| Metric | Value |
|---|---|
| total_data_rows | 6 |
| rows_with_findings | 0 |
| clean_rows_no_findings | 6 |
| finding_count | 0 |
| severity_counts | high 0, medium 0, low 0 |
| finding_counts_by_code | all six codes 0 |

`exceptions.csv` contains only the header row. "Clean" here only means no configured rule fired (see the next section).

### Demo run result

| Metric | Value |
|---|---|
| total_data_rows | 14 |
| rows_with_findings | 11 |
| clean_rows_no_findings | 3 (rows 6, 14, 15 — no rule fired only) |
| finding_count | 11 |
| severity_counts | high 6, medium 4, low 1 |
| RECORD_ID_DUPLICATE | 2 |
| FIELD_CONFLICT | 2 |
| REQUIRED_FIELD_MISSING | 2 |
| EMAIL_SYNTAX | 1 |
| EMAIL_DUPLICATE | 3 |
| PHONE_FORMAT_VARIANT | 1 |

Deliberate demo exceptions, in generated order:

| row_numbers | Code | Severity | Field | What the sample demonstrates |
|---|---|---|---|---|
| 2;3 | RECORD_ID_DUPLICATE | high | record_id | `L-3001` appears twice. |
| 2;3 | EMAIL_DUPLICATE | medium | email | Same `rowan.pike` key; second row adds surrounding whitespace and domain letter-case variation. |
| 4 | REQUIRED_FIELD_MISSING | high | company | `L-3002` has an empty company. |
| 5 | EMAIL_SYNTAX | medium | email | `L-3003` has a deliberately malformed double-`@` value in a reserved `.invalid` domain. |
| 7;8 | EMAIL_DUPLICATE | medium | email | `L-3005` and `L-3006` share `June.Alder@example.com` after ignoring outer whitespace and domain case; local-part case is identical. |
| 9 | REQUIRED_FIELD_MISSING | high | email | `L-3007` has a whitespace-only email. It is reported once as missing, not also as `EMAIL_SYNTAX`. |
| 10;11 | RECORD_ID_DUPLICATE | high | record_id | `L-3008` appears twice. |
| 10;11 | FIELD_CONFLICT | high | company | The two `L-3008` rows disagree on company. |
| 10;11 | EMAIL_DUPLICATE | medium | email | Both `L-3008` rows carry the same email, so the repeated ID also produces an email-duplicate finding. |
| 10;11 | FIELD_CONFLICT | high | phone | The two `L-3008` rows carry different phone numbers. |
| 12;13 | PHONE_FORMAT_VARIANT | low | phone | `L-3009` and `L-3010` use the same digits in two formats (`+1 555 010 0110` vs `+1-555-010-0110`); formatting note only. |

The two phone `raw_value` cells in generated `exceptions.csv` start with a display apostrophe (`'+1 ...`) because they begin with `+`; all other demo exception cells are unchanged. The source file, JSON metadata, and generated XLSX keep the original values.

## What "clean" means

In this project, "clean" and `clean_rows_no_findings` mean exactly one thing: **no finding was emitted by the configured ruleset for that row during this run**. It is not verified that a row is a real company or person, that an email exists or is deliverable, that a phone works, that the data is accurate or complete, that the lead was genuinely approved, that it is an HQL, or that processing is compliant. "Clean" is relative to the rules JSON and input: change the rules, columns, or normalization behavior and the count can change. Demo rows 6, 14, and 15 are "clean" only in this narrow sense, and the clean sample's shared company domain is intentionally not treated as a duplicate.

## Limitations

- **Scope is small by design.** Six rules cover only required fields, a narrow email formatting screen, normalized email duplicates, normalized record-ID duplicates, same-ID conflicts on configured fields, and same-digit phone format variants. Other data-quality problems are not detected.
- **Email syntax only.** Deliverability, mailbox existence, domain ownership, MX, SMTP, spam traps, and role-account quality are out of scope and never tested. The ASCII screen can flag unusual but legal addresses (quoted local parts, internationalized addresses, rare TLD forms) for human review; that is not an RFC-validity or "invalid mailbox" finding.
- **Explicit-key dedup can miss or over-flag.** Email duplicates are only detected within one configured email field and within one file; cross-field, cross-file, external-list, and fuzzy duplicates are not checked. Local-part case is deliberately not folded, so `June.Alder@example.com` and `june.alder@example.com` are not flagged as duplicates. Values with multiple `@` or missing local/domain are skipped for duplicate comparison. Domain-only sharing is never a duplicate. IDs are not fuzzy-matched and are case-sensitive; a typo in one ID can hide a conflict or split a duplicate.
- **Conflicts are internal to one ID group.** Same-ID non-empty differing values are surfaced, not resolved. Blank values are not conflict evidence; conflicts across different or blank IDs are not inferred; email conflicts inherit the local-part-case-preserving email key; non-email fields are case-sensitive under text normalization, so cosmetic case differences can be flagged for human review. No majority vote, "best value", or correction is performed.
- **Phone check is only a formatting variant hint.** It only notices the same ASCII digit sequence appearing in different formats across rows. It does not validate numbering plans, country codes, extension text, or reachability; different numbers are not compared, and identical formatting is never flagged. Blank phone is not missing unless `phone` is added to `required_fields`.
- **Parsing assumptions.** CSV/TSV must be UTF-8 with an optional BOM and a first-row header; other encodings/delimiters are not guessed. XLSX formulas are not evaluated by this tool (`data_only=True` uses cached values; an uncached formula appears blank). Worksheet cell-to-text conversion is basic and does not validate dates, numbers, locale formats, or leading zeros already lost in the XLSX file. Merged cells are not expanded.
- **Grouped raw values are flattened for display.** `raw_value` joins distinct originals with `" | "`; if an original contains that literal sequence or newlines, use `row_numbers` and the source file for unambiguous per-row context.
- **CSV neutralization is a display mitigation, not a full sanitizer.** `exceptions.csv` and `summary.csv` prefix an apostrophe when text starts (after optional whitespace) with `=`, `+`, `-`, or `@`, or starts with tab/CR/LF/FF/VT, and `summary.json` remains raw. This follows a red-team-style CSV formula-injection precaution but cannot guarantee safe interpretation in every spreadsheet, importer, locale, or downstream tool; cells with dangerous characters later in the text are not altered, embedded quotes/newlines are only standard CSV quoting, and raw values are still sensitive. Review or import CSV exports with care. The generated workbook stores raw strings literally as text cells and never as executable formulas; this is separate from, and does not replace, CSV display neutralization. Inputs are never changed by this tool.
- **Workbook text limits fail closed instead of sanitizing.** A generated workbook cell must fit Excel XML/string limits: XML-invalid characters that reach a workbook text cell are rejected with `InputError`, and text over 32,767 characters is rejected rather than truncated. The tool does not silently strip or repair such input; the error names only the worksheet and cell, not the value. Clean or shorten the data upstream, or omit `--workbook`, if CSV/JSON output is acceptable.
- **Workbook presentation has not been visually inspected.** The XLSX export was checked programmatically for sheets, headers, row counts, raw text retention, literal text typing across all worksheets, absence of formula cells and formula `<f>` XML, fills, freeze panes, filters, and byte determinism. Its visual layout has not been opened and reviewed in Microsoft Excel or LibreOffice; colors/column widths are basic display aids, not a designed client report. Actual Excel behavior may vary by locale and version.
- **No real prospect list was processed.** Correctness evidence comes from synthetic samples and automated tests only. This sample is not client proof, not a performance or accuracy benchmark on messy real exports, and not evidence of market demand or revenue. Large-file performance was not benchmarked; the current implementation holds one input/report in memory.
- **No known unresolved functional bugs at handoff.** During implementation, openpyxl default treatment of leading `=` strings as formulas was identified and explicitly guarded for raw data cells. A lead pre-QA audit then found that untrusted input header names (and some other directly assigned header or dynamic text cells) could still be auto-typed as formulas. The fix routes every workbook text cell through one literal-string writer, adds fail-closed guards for XML-invalid characters and Excel 32,767-character cell limit (controlled `InputError`, no outputs written), and is covered by regressions with dangerous `=`, `+`, `-`, `@`, tab, and CR headers and raw values across all three worksheets, including raw XML checks for `<f>`. A test-harness concurrency bug was found during parallel verification: the first suite version shared one fixed project temp directory, so concurrent test runs could delete each others fixtures. Tests now use a unique system `tempfile.TemporaryDirectory` per test and clean it up automatically; product logic was not the cause. CSV formula-injection neutralization was added after the initial run and is covered by dedicated regression tests, including dangerous text in `record_id`, `field`, `raw_value`, `message`, and summary metadata. If a genuine defect is found, record it honestly rather than treating the sample outputs as proof it cannot happen.

## Privacy note

This repository is synthetic only; do not treat it as a template for publishing real leads. Real data needs an agreed lawful basis for the specific processing purpose, data minimization, and preferably de-identification before QA. Confirm with the client which fields are necessary, avoid uploading real data to tools or services without approval, restrict access to inputs and reports, and set retention/deletion rules. Reports intentionally include original row content and row numbers, so generated `exceptions.csv`, `summary.json`, `summary.csv`, and `findings.xlsx` should be handled as sensitive as the source; the CSV leading-apostrophe display prefix is not de-identification. The script makes no network calls, but running locally does not by itself guarantee compliance with privacy, marketing, or data-protection law; this project provides no legal advice and no compliance certification.

## Tests and verification

Run the full suite from this directory:

```bash
python -m unittest discover -s tests -v
```

The 41 tests cover: zero findings on the clean sample; every deliberate demo finding and its exact code/severity/row/value; untouched synthetic inputs; deterministic reruns of CSV, JSON, and XLSX artifacts; output-collision refusal; rules schema and malformed JSON errors; configurable severities and disabled optional checks; blank/BOM/header-only/malformed CSV handling; missing-column failures; exact duplicate-ID versus field-conflict behavior; local-part case preservation for email keys; phone-format low-severity grouping; Unicode whitespace and NFKC; reordered/custom column mapping; blank-record and quoted-newline row numbers; TSV with BOM and embedded tabs/newlines; XLSX sheet selection, row mapping, annotated workbook contents, corrupt XLSX handling, and formula-safe text cells; workbook literal typing of untrusted headers beginning `=`, `+`, `-`, `@`, tab, or CR plus raw dangerous values across Summary, Exceptions, and Input_Review, asserting zero formula or error cells in all worksheets, no `<f>` formula XML, exact raw text retention, and retained CSV display neutralization; controlled `InputError` failures with no outputs for XML-invalid control characters in headers, raw values, Exceptions derived text, or rules metadata, and for workbook text over 32,767 characters; CSV neutralization of all dangerous leading prefixes (including leading whitespace) across `record_id`, `field`, `raw_value`, `message`, and summary metadata, numeric metric preservation, and raw-value retention in JSON and workbook; static AST inspection that the implementation imports no network/process modules; and README coverage/no absolute machine paths.

The actual test run is [outputs/test_run.txt](outputs/test_run.txt). The environment used for the recorded runs was Python 3.13.14 and openpyxl 3.1.5. Implementation imports were verified statically; tests use `subprocess` only to invoke this local CLI. Each test receives its own isolated `tempfile.TemporaryDirectory` outside the sample directory and removes it automatically, so concurrent or repeated test runs do not share fixtures. The recorded test output is the actual result of the final run; unittest writes its verbose test listing to stderr.
