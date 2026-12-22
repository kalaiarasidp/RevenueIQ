with cash as (
    select cutoff_at,known_at,count(*) event_count,count(*) filter(where exclusion_reason is not null) excluded_events,
           sum(source_cash_paise) source_cash,
           sum(source_cash_paise) filter(where exclusion_reason is not null) excluded_cash
    from {{ ref('int_cash_ledger') }} group by 1,2
), bills as (
    select cutoff_at,known_at,count(*) scheduled,count(expected_paise) eligible,
        count(*)-count(expected_paise) excluded_obligations,
        sum(billed_paise) filter(where expected_paise is null) excluded_billed,
        sum(expected_paise) expected,sum(billed_paise) billed,sum(net_cash_paise) included_cash,
        bool_or(provisional) provisional,max(provisional_reason) provisional_reason
    from {{ ref('fct_obligation_reconciliation') }} group by 1,2
)
select cutoff_at,known_at,coalesce(scheduled,0) scheduled,coalesce(eligible,0) eligible,
       coalesce(excluded_obligations,0) excluded_obligations,coalesce(event_count,0) event_count,
       coalesce(excluded_events,0) excluded_events,expected/100.0 expected_inr,billed/100.0 billed_inr,
       coalesce(source_cash,0)/100.0 source_inr,coalesce(included_cash,0)/100.0 included_inr,
       coalesce(excluded_cash,0)/100.0 excluded_inr,
       coalesce(source_cash,0)-coalesce(included_cash,0)-coalesce(excluded_cash,0) control_residual_paise,
       provisional,provisional_reason,coalesce(excluded_billed,0)/100.0 excluded_billed_inr
from bills full join cash using(cutoff_at,known_at)
