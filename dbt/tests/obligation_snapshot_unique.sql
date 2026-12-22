select obligation_id, cutoff_at, known_at
from {{ ref('fct_obligation_reconciliation') }}
group by obligation_id, cutoff_at, known_at
having count(*) <> 1
