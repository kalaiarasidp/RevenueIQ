-- Recommendations are valid for the newest report only. Older restatements
-- remain auditable even if a subsequent charge has settled.
with latest as (
    select cutoff_at,known_at from {{ ref('int_snapshot_feeds') }}
    order by cutoff_at desc,known_at desc limit 1
)
select i.* from {{ ref('fct_obligation_issues') }} i join latest using(cutoff_at,known_at)
where actionable and review_status='READY_FOR_REVIEW'
