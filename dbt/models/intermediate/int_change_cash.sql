-- One record per canonical transaction and obligation across the comparison.
-- The saved ledger determines inclusion, including exclusions at each clock.
with ledger as (
    select l.*,coalesce(l.provider_settlement_id,charge.provider_settlement_id) settlement_id
    from {{ ref('int_cash_ledger') }} l
    left join {{ ref('int_cash_ledger') }} charge
      on charge.cutoff_at=l.cutoff_at and charge.known_at=l.known_at
     and charge.payment_event_id=l.charge_id and charge.provider_name=l.provider_name
    where l.event_type in ('settled','refunded') and l.seq=1
)
select t0,t1,obligation_id,provider_name,event_type,transaction_id,settlement_id,
       source_event_id,occurred_at,received_at,source_cash_paise,
       bool_or(cutoff_at=t0 and known_at=t0 and exclusion_reason is null) included_s0,
       bool_or(cutoff_at=t0 and known_at=t1 and exclusion_reason is null) included_s1,
       bool_or(cutoff_at=t1 and known_at=t1 and exclusion_reason is null) included_s2,
       string_agg(distinct exclusion_reason,', ' order by exclusion_reason) exclusions
from {{ ref('int_change_windows') }} w join ledger
    on (cutoff_at,known_at) in ((t0,t0),(t0,t1),(t1,t1))
group by t0,t1,obligation_id,provider_name,event_type,transaction_id,settlement_id,
         source_event_id,occurred_at,received_at,source_cash_paise
