{{ config(materialized='table') }}
with flags as (
    select cutoff_at,known_at,obligation_id,run_id,primary_reason,flag issue_code,
           flag=primary_reason is_primary,exception_reason,failed_attempts,invoice_source_event_ids,
           settlement_ids,refund_ids,provisional_reason,
           flag in ('collection_risk','excess_cash','cash_exception','partial_collection',
                    'failed_attempt','refund','negative_balance') needs_cash,
           flag in ('collection_risk','excess_cash','cash_exception','unbilled_amount',
                    'overbilling','contract_evidence_exception','negative_balance') actionable
    from {{ ref('fct_obligation_reconciliation') }}
    cross join lateral unnest(issue_flags) a(flag)
), checked as (
    select f.*,g.affected_sources,g.hold_reason,g.completeness,
           case when not actionable then 'EVIDENCE'
                when g.hold_reason is not null then 'HOLD' else 'READY_FOR_REVIEW' end review_status
    from flags f cross join lateral (
        select array_agg(source_name order by source_name) filter(where not complete) affected_sources,
               jsonb_object_agg(source_name,complete_through) completeness,
               case when count(*)=0 then 'Missing checkpoints'
                    else string_agg(source_name||' '||feed_status||' through '||
                        coalesce(complete_through::text,'unknown'),', ' order by source_name)
                        filter(where not complete) end hold_reason
        from {{ ref('int_snapshot_feeds') }} s
        where s.cutoff_at=f.cutoff_at and s.known_at=f.known_at
          and (f.needs_cash or s.source_name not in ('payment_events','refunds'))
    ) g
)
select *,review_status='READY_FOR_REVIEW' and issue_code='collection_risk' and is_primary
       as recommend_collection
from checked
