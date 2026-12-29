# Small, fixed-scope data QA pilots

Tideweaver Studio is an independent, AI-assisted automation practice. I build small, deterministic Python tools that check tabular data and flag exceptions for a human to review.

My public payout-reconciliation sample is synthetic and free to inspect: [README and reproducible test results](https://github.com/dddg244bkb-gif/tideweaver-demo/blob/main/recon-qa-demo/README.md). It is a portfolio sample, not a client case study or evidence of income.

I am opening a small number of first paid pilots. Each covers **one agreed dataset, one written rule set, and one consolidated revision round**. I prefer starting on synthetic or de-identified data, and nothing outside the written scope is silently included.

## Option A — Payout, order and bank exception checker
**Indicative first-pilot fee: USD 120–180.**

For bookkeeping, e-commerce and data teams whose payouts, signed order events and bank deposits do not agree. The deterministic Python script checks declared order-event totals against each payout, and bank deposits against the payout they explicitly reference. The two layers stay separate; unexplained or missing evidence goes to an exception list instead of being forced to match.

Deliverables: reproducible script; summary JSON/CSV; per-payout, bank, order-component and exception CSV files; short run notes; optional read-only Excel display snapshot.

Best suited to one currency and an agreed CSV/export layout similar to the sample. This is a review aid, not an accounting system or accounting, audit, tax or legal advice. It does not log into platforms, move money, edit sources or guarantee a reconciliation, saving or recovery.

## Option B — Pre-delivery QA for manually approved lead lists
**Indicative first-pilot fee: USD 75–125.**

For small marketing or research teams that already hold a lawfully collected list they have manually approved. Apply one agreed rule set to normalize fields and flag possible duplicates, malformed contact fields and internal conflicts. Deliver normalized output, a row-referenced flag sheet and count summary; flag rows for human decision without silently deleting them.

This does not scrape, enrich, contact prospects, score or certify leads as high quality. It does not verify consent or legal compliance; the client remains responsible for the list and its lawful basis.

A working synthetic sample for this option is public: [pre-delivery QA sample and reproducible checks](lead-preqa-demo/README.md). It uses only fictional retained-domain rows and is not a client case study. It flags rule-based exceptions for human review; it does not verify deliverability or legal compliance, score intent, certify HQL status or approve a list.

## Option C — Spreadsheet or CSV cleanup and reconciliation script
**Indicative first-pilot fee: USD 45–90.**

For one small, messy one- or two-file dataset. Agree written rules to normalize selected fields, reconcile agreed keys or totals, and list exceptions. Deliver cleaned CSV outputs, an exception sheet, a change log, count/total summary, the script and short run notes.

Not included: live accounting or bank integrations, manual data entry, PDF/image OCR, database builds or accounting advice. Source files are never edited in place.

## How a first pilot works

1. **Scope:** agree the input format, outputs, objective acceptance checks and privacy needs in writing.
2. **Synthetic check:** validate the rules on synthetic data first and record expected results.
3. **Pilot run:** only after privacy and confidentiality arrangements are agreed, run the frozen rules on the agreed de-identified dataset and prepare deliverables.
4. **Acceptance:** check outputs against the written criteria, complete the included consolidated revision round, and hand over.

Proposed milestone split: **50% before kickoff and 50% after written acceptance at handoff**. The exact fee, deliverables, payment method and timing are documented before work starts. No payment should be sent until those terms and a legitimate payment method are confirmed in writing.

**Current payment status:** as of 30 December 2026, no payment collection or invoicing rail has been verified as ready for this practice. I can discuss scope and prepare a written proposal, but I cannot yet request a deposit, send payment instructions or promise a payout date. Any pilot depends on first confirming a lawful, working payment path with you.

No passwords, one-time codes, API keys or account access are needed; work is from exported files only. No real personal or financial data is accepted before the privacy, confidentiality and legal basis are agreed in writing. If that is not practical, we can stop at a synthetic pilot.

## Start with a message, not your data

Email **leeyeey2k@gmail.com** with the subject **Data pilot: Option A / B / C**. Tell me briefly what process is manual today, the export format, approximate row count, currency if relevant, and what a useful output would look like. Please do not attach real personal or financial records or credentials to a first message.

If one of these bounded pilots does not fit, I will say so rather than bend it into a larger promise.
