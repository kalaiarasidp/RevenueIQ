-- Recompute line and settlement totals separately from source for the current snapshot.
with params as ({{ snapshot_parameters() }}),
bills as (
    select obligation_id,sum(gross-credits) billed
    from {{ ref('stg_invoices') }} group by 1
), cash as (
    select obligation_id,sum(source_cash_paise) paid
    from {{ ref('int_cash_ledger') }} join params using(cutoff_at,known_at)
    where exclusion_reason is null group by 1
)
select f.obligation_id
from {{ ref('fct_obligation_reconciliation') }} f join params using(cutoff_at,known_at)
left join bills using(obligation_id) left join cash using(obligation_id)
where f.run_id='{{ invocation_id }}' and
     (billed_paise is distinct from coalesce(billed,0) or net_cash_paise is distinct from coalesce(paid,0))
