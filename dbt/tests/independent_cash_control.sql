-- Use visible canonical source cash independently of invoice matches.
with params as ({{ snapshot_parameters() }}),
source_rows as (
    select distinct on (provider_name,event_type,
        coalesce(provider_settlement_id,refund_id,source_event_id))
        case when event_type='settled' then amount_paise else -amount_paise end as signed_paise
    from {{ source('billing','payment_events') }} cross join params
    where event_type in ('settled','refunded') and occurred_at<=cutoff_at and received_at<=known_at
    order by provider_name,event_type,coalesce(provider_settlement_id,refund_id,source_event_id),
             received_at,payment_event_id
), report as (
    select * from {{ ref('obligation_coverage') }} join params using(cutoff_at,known_at)
)
select * from params
where coalesce((select sum(signed_paise) from source_rows),0)
      <> coalesce((select (included_inr+excluded_inr)*100 from report),0)
  and exists(select from {{ ref('int_cash_ledger') }} join params using(cutoff_at,known_at)
             where run_id='{{ invocation_id }}')
