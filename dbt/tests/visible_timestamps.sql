select source_event_id from {{ ref('int_cash_ledger') }}
where occurred_at>cutoff_at or received_at>known_at or received_at<occurred_at or cutoff_at>known_at
