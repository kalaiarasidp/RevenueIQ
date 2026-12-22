# Synthetic data generation

From the repository root set `$env:PYTHONPATH = (Resolve-Path src).Path` or install the package locally.

```powershell
python -m revenueiq.generate --seed 42 --start-month 2025-01 --months 18 --customers 500 --scenario faulted --output-dir data/generated/dev-42
python -m revenueiq.generate --seed 42 --start-month 2025-01 --months 18 --customers 500 --scenario clean --output-dir data/generated/clean-42
```

The development default is 500 customers across 18 months. A 10,000 customer, 24 month run is available through the same options after profiling, for example `--customers 10000 --months 24`. The local scale check is recorded in [audit.md](audit.md).

## Generation and truth boundary

The generator first creates subscription cohorts, plan and renewal histories, scheduled monthly obligations, and weekly usage. It then assigns controlled faults and writes observed invoice, discount, credit, payment event, and raw delivery records. Each obligation belongs to one synthetic subscription and billing period. Cohorts begin in different months, cancellations change future eligibility, renewals use the original day with month-end clamping, and plan changes occur at renewal. Weekly usage has four weekly observations per renewal with deterministic variation and seeded noise.

Faulted runs include absent invoices, expired and valid discounts, partial payments, approved credits, late arrivals, webhook redeliveries, separate duplicate charges, partial refunds, and failed attempts followed by successful retries. Some cases combine a primary fault with a late event. A fault label is never derived from an identifier. Repeated deliveries keep one source event ID and distinct raw delivery IDs. Separate successful charges get separate settlement IDs.

Each output directory contains only observed inputs and `manifest.json`. The manifest records seed, generator version, requested scale, scenario counts, row counts, and SHA-256 checksums for observed CSV files. The answer key is written in a sibling `evaluation_only` directory, outside the observed input directory. It contains case class, expected contractual amount, affected amount in paise, and event and receipt times. A missing invoice uses the scheduled time. Other event cases use the final payment event. Load that key only in evaluation code. Do not copy it to PostgreSQL, dbt sources, model features, or dashboards.

The `clean` scenario keeps the same general schedules and usage generation while writing full invoices and one successful settlement for each obligation. Its fault counts are zero. The generator refuses to overwrite previous output or an existing key. Use a new output path for each run so prior artifacts remain intact.

## Assumptions and limitations

- All IDs and activity are synthetic. No scraped, customer, payment-provider, or personal data is used.
- Amounts are integer INR paise. V1 omits tax, FX, proration, multiple currencies, real payment behavior, and accounting revenue.
- A generated price is selected from three synthetic plan prices. Random cancellation risk depends on month offset and seeded draws. This is a teaching mechanism, not an empirically calibrated churn model.
- The seed makes the same inputs reproducible for a fixed Python generator version. Changes to generation logic can change outputs, so compare version and checksums in the manifest.
- Fault assignment is controlled and intentionally visible through observable records. Real billing errors may correlate and overlap differently. This dataset is unsuitable for estimating real-world fault rates, model performance, customer behavior, or payment recovery.
- The answer key supports evaluation and must remain inaccessible to any feature-building or reporting step under test.
- A clean control tests the ordinary full-invoice, successful-payment path. It does not model all legitimate billing edge cases.
- The larger run should be used only after measuring memory and run time on the target laptop. The generator streams one customer's history at a time. Ingestion reads one CSV file at a time into memory.
