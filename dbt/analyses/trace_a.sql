select f.cutoff_at,f.known_at,f.obligation_id,f.expected_paise,f.billed_paise,
       f.net_cash_paise,f.failed_attempts,f.provisional_reason,l.source_event_id,
       l.event_type,l.occurred_at,l.received_at,l.transaction_id,l.source_cash_paise
from analytics.fct_obligation_reconciliation f
left join analytics.int_cash_ledger l using(cutoff_at,known_at,obligation_id)
where f.obligation_id='obligation_A'
order by f.cutoff_at,f.known_at,l.occurred_at;
