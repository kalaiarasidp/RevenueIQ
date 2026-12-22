{{ config(materialized='incremental', incremental_strategy='append', full_refresh=false) }}
with params as ({{ snapshot_parameters() }}),
events as (
    select l.* from {{ ref('int_cash_ledger') }} l join params using(cutoff_at,known_at)
), settlements as (
    select obligation_id,sum(amount_paise) paid,string_agg(transaction_id,',' order by transaction_id) ids
    from events where event_type='settled' and exclusion_reason is null group by 1
), refunds as (
    select obligation_id,sum(amount_paise) refunded,string_agg(transaction_id,',' order by transaction_id) ids
    from events where event_type='refunded' and exclusion_reason is null group by 1
), evidence as (
    select obligation_id,count(*) filter(where event_type='failed') failures,
      count(*) filter(where exclusion_reason is not null and exclusion_reason<>'repeated_notification') exceptions
    from events group by 1
), amounts as (
    select o.*,coalesce(p.paid,0) settled_paise,coalesce(r.refunded,0) refunded_paise,
           coalesce(p.paid,0)-coalesce(r.refunded,0) net_cash_paise,
           coalesce(p.ids,'') settlement_ids,coalesce(r.ids,'') refund_ids,
           coalesce(e.failures,0) failed_attempts,coalesce(e.exceptions,0) cash_exceptions,
           f.provisional_reason,f.provisional_reason is not null provisional,
           coalesce(o.invoice_due_at,o.due_at)+make_interval(hours => {{ grace_hours() }}) overdue_at,
           '{{ invocation_id }}' run_id
    from {{ ref('int_obligation_schedule') }} o
    left join settlements p using(obligation_id) left join refunds r using(obligation_id)
    left join evidence e using(obligation_id) cross join {{ ref('int_feed_status') }} f
), bridge as (
    select *,case when expected_paise is not null then greatest(expected_paise-billed_paise,0) end underbilling_paise,
       case when expected_paise is not null then greatest(billed_paise-expected_paise,0) end overbilling_paise,
       greatest(billed_paise-net_cash_paise,0) outstanding_paise,
       greatest(net_cash_paise-billed_paise,0) excess_cash_paise,
       expected_paise-net_cash_paise bridge_lhs_paise
    from amounts
), flags as (
    select *,underbilling_paise-overbilling_paise+outstanding_paise-excess_cash_paise bridge_rhs_paise,
      array_remove(array[
        case when expected_paise is null then 'contract_evidence_exception' end,
        case when cash_exceptions>0 then 'cash_exception' end,
        case when least(expected_paise,billed_paise,net_cash_paise)<0 then 'negative_balance' end,
        case when overbilling_paise>0 then 'overbilling' end,
        case when excess_cash_paise>0 then 'excess_cash' end,
        case when underbilling_paise>0 then 'unbilled_amount' end,
        case when outstanding_paise>0 and cutoff_at>=overdue_at then 'collection_risk' end,
        case when outstanding_paise>0 and cutoff_at<coalesce(invoice_due_at,due_at) then 'not_yet_due' end,
        case when outstanding_paise>0 and cutoff_at>=coalesce(invoice_due_at,due_at)
                  and cutoff_at<overdue_at then 'within_grace' end,
        case when invoice_count=0 then 'missing_invoice' end,
        case when net_cash_paise>0 and outstanding_paise>0 then 'partial_collection' end,
        case when failed_attempts>0 then 'failed_attempt' end,
        case when expired_at_renewal then 'expired_discount' end,
        case when refunded_paise>0 then 'refund' end,
        case when provisional then 'incomplete_feed' end
      ],null) issue_flags
    from bridge
)
select *,bridge_lhs_paise-bridge_rhs_paise bridge_residual_paise,
       case when issue_flags[1] in ('failed_attempt','expired_discount','refund','incomplete_feed')
            then 'reconciled' else coalesce(issue_flags[1],'reconciled') end primary_reason,
       invoice_count=0 missing_invoice_flag, outstanding_paise>0 and cutoff_at<coalesce(invoice_due_at,due_at) not_yet_due_flag
from flags
{{ new_snapshot() }}
