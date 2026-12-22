# Local verification

The audit used Python 3.14.3, PostgreSQL 17.12 on Windows, dbt Core 1.12.8, and dbt-postgres 1.11.0. PostgreSQL ran in a separate loopback cluster on port 55489. Docker Compose configuration validated, but its engine was unavailable. Native runs used process environment variables. See [setup and commands](../README.md).

| Prompt area | Evidence |
| --- | --- |
| Scope and metrics | [Definitions](metrics.md) cover the bridge, timing, uncertainty and owner rationale. Each amount uses integer paise. |
| Setup | One virtual environment. The adapter version is independent of the Core version. pip check and an offline reinstall check against constraints passed. |
| Data model | Five versioned migrations recorded. Repeating the runner applied zero versions. January 31, February 28 and March 31, 2025 returned from PostgreSQL. |
| Independent fixture | Six obligations, ten deliveries and nine payment events. A had two failures and one real charge. F had two real charges. |
| Generator | Seed 42 produced 2,889 obligations for 500 customers over 18 months in about 0.56 s. The 10,000 by 24 generation run produced 67,581 obligations in about 13 s. These are local elapsed times, not warehouse performance estimates. |
| Ingestion | PostgreSQL tests cover an initial load, identical and reordered replay, late receipts, bad references and values, immutable conflicts, rollback and restart. Original settlement total remained 330,000 paise after replay. A genuinely new test settlement raised it to 430,000 within a rolled back test. |
| Visibility | In a fresh analytics schema, the three builds retained 6, 12 and 18 rows respectively. Saved rows were compared including provenance. Every case and total matched the hand answers. |
| Eligibility | Tests cover cancellation on either side of renewal, month end, effective plan change, zero price, missing price, overlapping terms, conflicting discounts, discount expiry and absent invoice. |
| Reconciliation | 27 pytest checks with integration enabled. Each fixture build passed 25 dbt checks across 13 models. Three lines and two failed attempts on A left billed value at 100,000 paise after a credit. Two partial refunds plus a repeated refund notification yielded 98,000 paise cash. |
| Coverage | Development data had 2,889 eligible obligations, 3,117 events and 231,886,700 paise of net cash, with zero control residual. A separate test excluded 200 paise of unmatched cash and still balanced. |

## December review outcomes

| Cutoff / knowledge, midnight UTC | Net cash INR | Gap INR | Review |
| --- | ---: | ---: | --- |
| Dec 4 / Dec 4 | 1,700 | 1,900 | Payment feed incomplete. A, C and F held. B and D ready. |
| Dec 4 / Dec 7 | 2,700 | 900 | A closes on late receipt. C and F are released for this historical cutoff. |
| Dec 7 / Dec 7 | 3,300 | 300 | C has settled. B and D total INR 600 underbilling. F has INR 300 excess cash. No collection recommendation. |

## Operating boundaries

- The ingestion CLI reads named observed CSVs and runs database writes under `revenueiq_ingest`. The role has no server file access. The answer key is outside the input path. A user who owns the generated files can still read them at the OS level. Use separate filesystem accounts for adversarial access isolation.
- A transaction covers staging, raw data, accepted events, rejects, file hashes and batch status. A rollback leaves no success marker. A bad file header aborts the load. Row rejects are inspectable in `meta.ingestion_rejects`. File elapsed milliseconds measure cumulative time from load start. Physical deliveries and the corresponding canonical export describe the same payments.
- Cash control starts at visible, distinct canonical transactions. Inspect `fct_rejected_payments` for rejected inputs, `fct_unmatched_cash` for excluded events, and `fct_orphan_invoices` for invoices without an eligible schedule. Failed retries are evidence. Use `obligation_coverage` for counts and rupees.
- The schedule uses UTC anniversaries and source IDs when available. Missing or ambiguous contract amounts remain null. A full waiver can give zero. Routing priority is contract exceptions, cash exceptions, negative balances, overbilling, excess, underbilling, outstanding by age, then missing invoice. Keep all flags for evidence. Sum money only from the obligation fact.
- Use `issue_review_history` for historical decisions and `current_review_queue` for the newest report. The ingestion CLI checks for newer observations after commit and rebuilds held cutoffs. Replaying a file also retries that check. The historical three-build test verified the transitions. No background service runs.
- Keep one writer per dbt target and a dedicated database per generated population. The CSV adapter targets these synthetic formats, with one price per catalogue month and one line per invoice export. The SQL also accepts multiple warehouse lines. Provider-specific integrations, simultaneous dbt writers, large-scale warehouse loading and Docker runtime remain unverified.
