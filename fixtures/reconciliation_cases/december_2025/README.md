# December 2025 reconciliation cases

These six synthetic obligations are isolated from random benchmarks. Amounts are integer INR paise. All timestamps are UTC. The expected results in `expected_results.json` were calculated by hand.

## Inputs

- `obligations.csv` anchors all six cases, including D without an invoice. The schedule, contract terms, discount snapshots and invoices occur and arrive at December 1 00:00, the common due time.
- `contract_terms.csv`, `discounts.csv` and `invoices.csv` distinguish list price from billed amounts. Validity is [start, end). B's discount expires at the start of December 1, exactly when E's begins.
- `raw_deliveries.csv` has ten webhook deliveries. `payment_events.csv` lists the nine corresponding business events with first receipt times. Use these as two views of the same payments. Adding both would count cash twice. A has two failures and one settlement delivered twice. F has two separate settlement IDs for equal amounts.
- `source_checkpoints.csv` records the checkpoint time and its arrival. The December 4 payment watermark covers events through December 1 00:00. Later rows already received still count. The report is provisional. The other feeds are complete, and payments catch up by December 7. A, C and F are held at first. B and D can proceed to billing review.

## Expected reports

Include events with `occurred_at <= cutoff_at` and `received_at <= knowledge_at`. Use checkpoints available by the knowledge time. All report times below are midnight UTC.

| December cutoff | Known by | E | B | P | U | V | O | X | E - P |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 4 | 360000 | 300000 | 170000 | 60000 | 0 | 160000 | 30000 | 190000 |
| 4 | 7 | 360000 | 300000 | 270000 | 60000 | 0 | 60000 | 30000 | 90000 |
| 7 | 7 | 360000 | 300000 | 330000 | 60000 | 0 | 0 | 30000 | 30000 |

A settled on December 2. Its first delivery on December 5 changes the December 4 restatement by 100000 paise. C settled on December 6, so its 60000 paise first counts at the December 7 cutoff. B and D contribute 10000 and 50000 paise of underbilling throughout. F's excess cash stays at 30000 paise.

## Verification

Run the independent input and arithmetic checks from the repository root.

```powershell
python -m pytest -q tests\test_december_fixture_expectations.py
```

The repository's PowerShell snapshots command compares dbt output with the independent answers. Check all six obligation IDs exactly once per report, each metric and signed gap, the identity residual, the portfolio totals and feed status. Verify that processing the raw deliveries produces the same nine events and counts A once and F twice.
