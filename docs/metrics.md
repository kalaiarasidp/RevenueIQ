# Reconciliation metrics and review policy

## Scope and grain

The primary grain is one billable subscription per monthly billing period, keyed by `obligation_id`. An obligation is scheduled from the applicable subscription and versioned price terms even when invoice issuance fails. Each subscription has one plan in a period. Plan changes take effect at renewal. V1 uses a single currency (INR) and excludes proration, tax, and foreign exchange.

Keep invoices and payment attempts as separate records. Preserve cancellations, authorized credits, valid concessions, failed attempts, and reversals as evidence. Price terms are versioned by effective date so a period can be reconciled to the terms in force for that period. A failed invoice or payment attempt does not erase the scheduled obligation.

## Amount definitions

Calculate each amount per eligible obligation first, then sum the obligation results. Do not derive portfolio totals by netting unrelated obligations before applying the formulas.

| Symbol | Definition |
| --- | --- |
| `E` | Agreed price less valid discounts and authorized credits. |
| `B` | Issued invoice total net of invoice credits. Missing invoice is represented as missing evidence and zero issued billing for the identity; it is not a zero-price obligation. |
| `P` | Successful, distinct settled cash less linked refunds. Failed attempts and reversals are not settled cash. |
| `U` | Underbilling: `max(E - B, 0)`. |
| `V` | Overbilling: `max(B - E, 0)`. |
| `O` | Outstanding: `max(B - P, 0)`. |
| `X` | Excess cash: `max(P - B, 0)`. |

For every obligation:

`E - P = U - V + O - X`

Since `U - V = E - B` and `O - X = B - P`, adding the two equalities gives `(E - B) + (B - P) = E - P`. This identity is a reconciliation of contractual charges, billed amounts, and net settled cash. Validate it per obligation before summing.

`U` and `V` describe the gap between contractual charges and invoice billing. `O` and `X` describe the gap between invoice billing and net settled cash. A flag is evidence used to explain or route a case; it is never another amount to add to the identity.

## Interpretation and exclusions

- Keep contractual charges (`E`), collections (`P`), exposure (`U`, `V`, `O`, `X`), and accounting revenue as distinct concepts. This project does not calculate accounting revenue.
- Report missing invoices separately from obligations whose agreed price is zero. A missing invoice means no issued invoice evidence; it does not mean no contract charge.
- Distinguish partial collection from a failed retry: partial collection has some successful, distinct settled cash but less than the relevant billed balance; a failed attempt contributes no cash to `P`.
- Retain negative balances and ambiguous payment/refund matches in an exception register for review. Do not silently floor, discard, or assign ambiguous amounts.
- Churn is outside this identity. Churn describes a subscription state or future obligation cessation; it is not a bridge component among contractual price, invoice billing, and settled cash for an existing obligation. Cancellation records remain available to establish which periods were eligible.

## Review timing and release policy

The owner chose 48 hours from the invoice due timestamp as the default. With an outstanding balance, the invoice is overdue at `cutoff >= due_at + 48 hours`. Earlier timestamps are either before due time or within grace. A paid invoice has no collection risk. For example, an invoice due December 1 at 10:00 UTC crosses the boundary on December 3 at 10:00 UTC. At 09:59 it is still within grace.

The owner selected this window to allow automatic retries, temporary payment failures and processing delays while limiting unnecessary alerts and customer contact. Equality gives a consistent boundary. The business assumption can be evaluated at 24, 48 or 72 hours using dbt's `grace_hours` variable or `BILLING_GRACE_HOURS` in the Python runner. Use separate analytics schemas for comparisons because saved snapshots retain their original policy.

The owner chose to display provisional amounts while delaying operational review of affected issues. This reduces false positives and incorrect financial conclusions while allowing independent issues to proceed. A dependency must have complete status and both watermarks at or beyond the cutoff. Missing checkpoints and null watermarks hold the issue.

- Billing issues depend on contract and price terms, the schedule, discounts, invoice data and applicable approved credits. The synthetic invoice and terms feeds cover invoice credits and pricing respectively. The December fixture has no separate credit feed.
- Cash issues additionally require settlements and refunds. Both arrive in the payment feed. For separate refund checkpoints set `separate_refunds: true`. Suppress collection recommendations while those dependencies are incomplete.
- The report may be provisional while independently supported billing issues are ready. Review status is recorded by issue. Only current, ready primary collection risks can prompt a recommendation. No live action occurs.
- On a later snapshot of the same cutoff, record a release when dependencies catch up or close the issue if the discrepancy disappears. The audit times use the knowledge time when this change was observed.

## Decision table for conflicting evidence

| Situation | Amount treatment | Review decision / evidence |
| --- | --- | --- |
| Contract obligation exists but invoice is absent | Keep `E`; use no issued billing in the identity (`B = 0` for the calculation) while retaining missing-invoice status. | Route as missing invoice only after required feeds are complete through cutoff; do not label it zero price. |
| Valid discount or concession falls within the effective price terms and approval rules | Reduce `E` once by the valid amount. | Retain the concession and its effective date/approval evidence. |
| Discount or concession is outside its effective dates, unauthorized, or duplicated | Do not reduce `E`. | Flag the conflict for review; do not add the flag as an amount. |
| Authorized credit applies to contractual price | Subtract it once in `E`; retain its authorization and linkage. | If authorization or linkage is ambiguous, disclose in the exception register. |
| Invoice credit is issued | Reduce `B` once as part of invoice total net of invoice credits. | Preserve the invoice-credit record; do not also deduct it from `P`. |
| Payment attempt failed, is pending, or was reversed before settlement | Exclude it from `P`. | Keep the attempt/reversal as evidence; never count an attempt as cash. |
| Multiple successful records may refer to the same settlement | Count only distinct settled cash in `P` when identity is established. | Hold ambiguous matches in the exception register rather than deduplicating by guess. |
| Refund is linked to a settled payment | Subtract the linked refund once from `P`. | Preserve payment-refund linkage; unresolved or over-refunded balances go to the exception register. |
| Net cash is negative after linked refunds | Preserve negative `P` and resulting balances. | Disclose the negative balance in the exception register; do not floor it to zero. |
| A retry fails after an earlier partial settlement | Count only the earlier distinct settled cash in `P`; failed retry adds zero. | Identify partial collection and failed retry as separate evidence. |
| Outstanding balance reaches due time plus configured grace | Overdue at equality. | Assess feed completeness before recommending collection. |
| Required feed is stale or incomplete | Show available values as provisional. | Hold dependent issues, disclose source and completeness, and release independent issues. |
| Negative balances or conflicting source records remain | Preserve raw evidence and per-obligation calculation. | Add a disclosed exception; do not silently net across obligations. |
