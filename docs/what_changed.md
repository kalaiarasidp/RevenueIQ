# What changed?

The gap fell by ₹1,600 between the original December 4 report and December 7. Of that decrease, ₹1,000 was already paid before the first cutoff. Only ₹600 settled after the cutoff. The records do not establish whether a recovery action caused that payment.

| Snapshot at midnight UTC | Contract E | Net cash P | Gap G | Evidence |
| --- | ---: | ---: | ---: | --- |
| S0, Dec 4 known Dec 4 | ₹3,600 | ₹1,700 | ₹1,900 | Provisional payment feed |
| S1, Dec 4 known Dec 7 | ₹3,600 | ₹2,700 | ₹900 | A settled Dec 2 at 10:00. Its notification arrived Dec 5 at 09:00. |
| S2, Dec 7 known Dec 7 | ₹3,600 | ₹3,300 | ₹300 | C settled Dec 6 at 10:00. Its notification arrived at 10:01. |

All six obligations remain in the fixture. Both views therefore agree. The closing ₹300 gap still contains ₹600 underbilling and ₹300 excess cash on different obligations.

## Reading the report

Run the [snapshot command](../README.md#build-and-verify-all-three-december-snapshots) and use the following SQL files against billing_test.

1. [What changed?](../dbt/analyses/what_changed.sql) shows rupees for each phase and population. Choose one population. Adding the two populations would count the original book twice.
2. [Obligation explanations](../dbt/analyses/change_explanations.sql) shows contractual versions, discounts, credit IDs, invoice events, run IDs and signed components in paise. Filter on `in_original_population` to isolate the original book.
3. [Cash drill-through](../dbt/analyses/change_drillthrough.sql) lists settlement and refund IDs, source events, both UTC timestamps and actual inclusion in S0, S1 and S2. F's two distinct charges remain separate. A's repeated webhook contributes once.

For another window replace the two timestamps in the queries. The models discover all retained triples with t0 < t1. Each triple requires (t0,t0), (t0,t1) and (t1,t1). Original population means the stable obligation IDs present in S0, including exits. The whole book includes entrants at either step. Absence contributes zero at that endpoint. A present obligation with unknown E makes the corresponding gap unknown.

## Arithmetic and attribution

Revision holds business time fixed and measures G0 − G1. Movement holds knowledge fixed and measures G1 − G2. Each reduction is ΔP − ΔE, with deltas measured after minus before. Positive components narrow the gap. Negative components widen it.

- E contributions include new scheduled accruals, late contract entries, exits, price version corrections, discounts and authorized credits. A new invoice against an existing obligation can change billing without changing E or P. An exit identifies a population change and does not prove cancellation.
- P contributions distinguish settlements received after t0 for events through t0 from settlements occurring after t0. Refunds reduce cash. Exit cash removes prior collections from the book. Zero movement in P can conceal a settlement paired with a refund, so the report shows gross components.
- `unexplained_e` and `unexplained_p` retain signed differences without supporting evidence, including changes in match eligibility. Check `unexplained_rows` even when residuals offset. Each side and the combined reduction are tested independently.

In the additional PostgreSQL scenario, a ₹25 refund widened the original population gap by ₹25. An ₹80 accrual on a new subscription widened the whole-book gap by ₹105 in total. The tests also cover a corrected term, an exit, missing evidence, an unknown price and an unchanged window.
