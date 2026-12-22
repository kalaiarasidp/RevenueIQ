-- Run with cutoff='2025-12-04T00:00:00Z' and known_at='2025-12-07T00:00:00Z'.
select obligation_id, subscription_id, billing_period_start,
       expected_paise as E, billed_paise as B, net_cash_paise as P,
       underbilling_paise as U, overbilling_paise as V,
       outstanding_paise as O, excess_cash_paise as X,
       primary_reason, missing_invoice_flag, settlement_ids, refund_ids,
       bridge_lhs_paise, bridge_rhs_paise, bridge_residual_paise
from analytics.fct_obligation_reconciliation
where cutoff_at='2025-12-04T00:00:00Z' and known_at='2025-12-07T00:00:00Z'
order by obligation_id;
