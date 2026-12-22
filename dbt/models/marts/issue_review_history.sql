-- Compare only restatements of the same business cutoff.
with observations as (
    select distinct cutoff_at,known_at from {{ ref('int_snapshot_feeds') }}
), cases as (
    select cutoff_at,obligation_id,issue_code,min(known_at) opened_at
    from {{ ref('fct_obligation_issues') }} where actionable group by 1,2,3
), history as (
    select c.*,s.known_at,i.hold_reason,i.affected_sources,i.completeness,
           coalesce(i.review_status,'CLOSED') review_status,
           coalesce(i.recommend_collection,false) recommend_collection
    from cases c join observations s on s.cutoff_at=c.cutoff_at and s.known_at>=c.opened_at
    left join {{ ref('fct_obligation_issues') }} i on i.cutoff_at=c.cutoff_at
        and i.obligation_id=c.obligation_id and i.issue_code=c.issue_code and i.known_at=s.known_at
), transitions as (
    select *,lag(review_status) over(partition by cutoff_at,obligation_id,issue_code order by known_at) previous_status
    from history
)
select *,case when review_status='READY_FOR_REVIEW' and previous_status is distinct from review_status
              then known_at end released_at,
         case when review_status='CLOSED' and previous_status is distinct from review_status
              then known_at end closed_at
from transitions
