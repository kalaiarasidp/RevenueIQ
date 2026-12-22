with invalid as (
    select cutoff_at,known_at
    from {{ ref('fct_obligation_reconciliation') }}
    where expected_paise is not null
    group by 1,2
    having sum(expected_paise)-sum(net_cash_paise) is distinct from
           sum(underbilling_paise)-sum(overbilling_paise)+sum(outstanding_paise)-sum(excess_cash_paise)
)
select * from invalid
union all
select cutoff_at,known_at from {{ ref('obligation_coverage') }}
where control_residual_paise is distinct from 0 or known_at<cutoff_at
   or (provisional and provisional_reason is null)
