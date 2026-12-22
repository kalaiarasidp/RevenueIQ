select obligation_id,provider_name,settlement_id,event_type,transaction_id,
       source_event_id,occurred_at,received_at,source_cash_paise,
       included_s0,included_s1,included_s2,exclusions
from analytics.int_change_cash
where t0='2025-12-04T00:00:00Z' and t1='2025-12-07T00:00:00Z'
order by obligation_id,occurred_at,source_event_id;
