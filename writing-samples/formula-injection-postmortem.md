# The Header Was Data Too: A Formula-Injection Postmortem

*How a green test suite missed a formula-typed column header, and what I changed in my spreadsheet exporter.*

**Yee Lee · Tideweaver**

*Disclosure: I am Yee Lee, an independent AI-assisted builder at Tideweaver. This is an engineering postmortem of my own synthetic prototype, not client work, an audit, a security certification, or evidence of revenue. AI tools assisted in building the prototype and drafting this post.*

## Abstract

A pre-delivery QA prototype for manually approved lead lists had 38 passing tests and literal-string handling for raw data cells. A separate red-team probe replaced the header of an extra column that no rule read with `=1+1`. Reopened with openpyxl, `Input_Review!G1` had `data_type == 'f'`, and the worksheet XML contained `<f>`. The row values were data; the header, also data, was allowed to become a formula. This post explains the defect, the fix, and what the final 41 tests and a probe do and do not show.

## The tool and the failing case

The prototype is a local Python CLI. It reads a CSV, TSV, or XLSX list read-only, applies six narrow rules from a JSON file, and writes `exceptions.csv`, `summary.csv`, `summary.json`, and optionally an annotated `findings.xlsx` with three sheets: `Summary`, `Exceptions`, and `Input_Review`. The input models a human-approved list, using synthetic data only. The tool surfaces exceptions for a person to inspect: missing required fields, malformed email syntax, duplicate IDs or emails, conflicting values, phone format variants. It never approves, rejects, or repairs records. CSV and JSON use the standard library; XLSX uses openpyxl 3.1.5; nothing calls the network. I built it with AI assistance as a synthetic portfolio sample.

I knew openpyxl could turn strings beginning with `=` into formulas, so I forced raw data values in the workbook to be literal strings. The first suite was green: 38 tests passing.

Then a separate red-team probe changed the header of an extra column that no rule referenced to `=1+1`. Extra columns are allowed; rules only require the columns they configure. No rule used that header, but it was still untrusted input and still flowed into `Input_Review`. Reopened with openpyxl, `Input_Review!G1` had `data_type == 'f'`, and the worksheet XML contained `<f>`. The row values were already literal; the header was not. A string had chosen its own storage type.

My evidence is the generated file's structure: openpyxl readback and raw XML. I did not test whether a desktop spreadsheet would execute that formula, or visually inspect the workbook in Excel, WPS, or LibreOffice. The exporter wrote untrusted text as a formula; I did not observe execution.

## A type problem, not a character problem

The tempting fix is to reject or escape dangerous strings: block `=`, or prefix an apostrophe whenever a field looks risky. That ties safety to a character blocklist and to remembering every assignment site. What about leading spaces, tabs, carriage returns, a message quoting a record ID, rules metadata, the input filename, a sheet name?

The defect is a type error at the serialization boundary. openpyxl guesses a cell's type when `cell.value` is assigned; a leading `=` becomes a formula, so the text is active content in the workbook object model. Explicit typing fixes that decision for every text value, whatever its prefix.

"The rules never read that column" is not a trust boundary. Rules decide which checks produce findings; the exporter decides which fields appear in `Input_Review`, and extra columns are exported. Headers, error messages, and report metadata are all data. Every string from the input, rules, or derived text needs one invariant: in the workbook it is a literal string cell, verbatim, never a formula, error, or number.

## One writer for every text cell

The fix routes every workbook text cell through one helper, `set_text`: labels, configured names, untrusted headers, raw and joined values, codes, severities, messages, and metadata. Numbers stay numbers: finding counts and `source_row` are still integers.

```python
# Simplified from the real implementation.
ILLEGAL_XML = ...  # precompiled pattern for XML-invalid characters

def set_text(ws, row, column, value):
    cell = ws.cell(row=row, column=column)
    where = f"worksheet '{ws.title}', cell {cell.coordinate}"
    if len(value) > 32767:
        raise InputError(f"Workbook text too long at {where}")
    if ILLEGAL_XML.search(value):
        raise InputError(f"XML-invalid character at {where}")
    cell.value = value       # openpyxl may infer 'f' from a leading '='
    cell.data_type = "s"     # force literal string storage
    return cell

for col, name in enumerate(review_headers, start=1):
    set_text(review_sheet, 1, col, name)   # headers are data too
```

Assignment can re-infer type, so `cell.data_type = "s"` comes after assigning the value. The helper does not strip, quote, or rewrite text. `=1+1` remains that exact string; it simply cannot be a formula cell. Tests also cover `+`, `-`, `@`, leading tab, and carriage return.

## Display neutralization is not storage

CSV is a display layer. For text columns in `exceptions.csv` and `summary.csv`, the exporter prefixes an ASCII apostrophe when the first non-whitespace character is `=`, `+`, `-`, or `@`, or when leading whitespace contains tab, carriage return, line feed, form feed, or vertical tab. Counts and other integer metrics bypass this and stay plain numbers.

JSON and the workbook are storage layers. `summary.json` keeps raw metadata. The workbook keeps raw text as literal string cells, with no apostrophe. In the hostile fixture below, CSV shows `'=7+7 | L-3001` for a `record_id`, while the workbook keeps the raw `=7+7` as a string cell; CLI tests confirm raw rules metadata survives in `summary.json`.

The apostrophe is intentionally visible and never fed back into stored data. This is a leading-character mitigation, not a universal sanitizer: it does not touch dangerous characters later in a cell, and it cannot guarantee how every importer, locale, or downstream tool reads a CSV. Treat it as display text; keep the JSON or workbook as the raw record.

## Fail closed on unrepresentable text

The workbook path rejects text it cannot store: XML-invalid control characters and strings longer than 32,767 characters. It does not truncate or strip. All artifacts are rendered in memory first, including workbook bytes. If `set_text` raises `InputError`, the run exits with status 2, prints a short error naming the worksheet and cell but not the value, and writes nothing: no output directory, CSV, JSON, or workbook.

The probe confirmed this for an XML-invalid control character in a header and a 32,768-character header. Tests also cover control characters in raw values, derived `Exceptions` text, and rules metadata, plus an oversized raw value. These limits apply when `--workbook` is requested; a CSV/JSON-only run does not apply the 32,767-character cell limit.

## What the final checks show

The repaired version has 41 tests. The recorded author run (17.295 s) and the independent verification run (16.307 s, exit status 0, `OK`) both pass all 41. The suite asserts literal typing for dangerous headers and raw values across all three sheets, covering `=`, `+`, `-`, `@`, tab, and carriage return prefixes; zero cells typed `f` or `e`; no formula tags in worksheet XML; exact raw text retention; CSV neutralization; numeric preservation; and the no-output failures.

The separate probe runs the CLI in fresh temporary directories on synthetic fixtures, leaving samples untouched. In the retained hostile fixture, the demo list's unreferenced last column gets a formula-shaped header, and data cells get payloads with `=`, `+`, `-`, `@`, and leading tab or carriage return prefixes. Across three worksheets, the probe read 221 non-empty string cells and 41 numeric cells, with zero formula or error cells and zero formula tags in the worksheet XML. `Input_Review!G1` now returns type `s` with value `=1+1`. The probe supplies that header with a leading tab, which trimming removes; raw data keeps leading tab or carriage return. CSV display apostrophes were observed while raw literals survived in the workbook, and regenerated clean and demo outputs matched their four artifacts byte-for-byte by SHA-256.

This is one hostile fixture, not an exhaustive security test or proof that no other bug exists. All data was synthetic. The workbook was verified programmatically, not opened in desktop spreadsheet software or inspected visually. No real client data was processed, no customer validated it, and there is no compliance, deliverability, or security certification. The 41 tests and the probe support one invariant; they do not establish safety in every environment.

## How I would test an exporter next time

Test at the level of the produced file, not only your helpers.

1. Reopen the workbook with `load_workbook(path, data_only=False)` so formulas stay visible as formulas. For text cells that can carry external text, assert the exact value and `data_type == 's'`; for count and `source_row` cells, assert a numeric type and integer value.
2. Scan every sheet for cells typed `f` or `e`, not just the usually risky ones. Then open the XLSX as a ZIP and read every `xl/worksheets/*.xml` part. Assert sheet data is present and no formula element exists: checking only `<f>` misses `<f ...>` and `<f/>`; a pattern like `<f(?:\s[^>]*)?/?>` covers them.
3. Parse the exported CSV and inspect displayed cells: apostrophe for dangerous text, absent from numeric metrics. Load `summary.json` and assert raw strings are unchanged. Compare input bytes before and after to prove read-only behavior.
4. Build hostile fixtures at the CLI boundary: unreferenced and referenced headers, rules metadata, input filenames, raw cells, and derived messages. Try `=`, `+`, `-`, `@`, leading tab, and carriage return. My first suite only exercised paths I had guarded; the separate probe found one I had never treated as untrusted.
5. For limits, assert the exit code, empty stdout, no traceback, and absence of the output directory and every artifact. An error message alone does not show the run failed closed.

## Conclusion

The header was data too. An outside text value was allowed to choose its own type inside the workbook; one literal-string writer fixed that class of cell paths, and keeping counts numeric preserved usefulness. Separating CSV display handling from JSON and workbook storage mitigated spreadsheet risk without falsifying the record. The 41 tests and the probe are not a guarantee. They are a paper trail: the failure, the invariant, and the check that should have caught it.

**Checklist for spreadsheet exports**
- Treat every header, unread column, metadata value, filename, and derived message as untrusted text.
- Decide types explicitly: one literal-string writer for text; counts and row numbers stay numeric.
- Keep canonical JSON and workbook text verbatim. Document any CSV display neutralization and never round-trip it as raw data.
- Validate what the format cannot store before writing anything; fail closed without partial artifacts.
- Test the produced file: cell types with `data_only=False`, raw worksheet XML, and parsed CSV. Put unreferenced columns and rules metadata into adversarial fixtures; green tests prove only the cases you wrote.

*The synthetic sample, tests, and recorded outputs are public in the [Tideweaver demo repository](https://github.com/dddg244bkb-gif/tideweaver-demo/blob/745b3d070a539451db1e95cb0450f924aad9dc31/lead-preqa-demo/README.md).*
