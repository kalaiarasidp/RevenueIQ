select obligation_id,cutoff_at,known_at
from {{ ref('fct_obligation_reconciliation') }}
where expected_paise is not null and
      (bridge_residual_paise is distinct from 0 or
       expected_paise-net_cash_paise is distinct from
       underbilling_paise-overbilling_paise+outstanding_paise-excess_cash_paise)
