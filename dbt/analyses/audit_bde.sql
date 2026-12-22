-- Run after dbt build with cutoff='2025-12-04T00:00:00Z' and known_at='2025-12-07T00:00:00Z'.
-- The source lineage is kept beside each amount so these three cases can be reviewed directly.
select obligation_id, subscription_id, billing_period_start,
       plan_price_version_id, agreed_price_paise,
       discount_id, discount_paise, approved_credit_paise, expected_paise,
       invoice_source_id, invoice_source_event_ids, invoice_gross_paise,
       contract_event_id,discount_events,billed_paise,cutoff_at,known_at,
       case when invoice_count=0 then 'No issued invoice'
            when expired_at_renewal then 'Excluded expired discount'
            when discount_id is not null then 'Applied valid discount once'
            else exception_reason end as rule_applied
from analytics.fct_obligation_reconciliation
where cutoff_at='2025-12-04T00:00:00Z' and known_at='2025-12-07T00:00:00Z'
  and obligation_id in ('obligation_B', 'obligation_D', 'obligation_E')
order by obligation_id;
