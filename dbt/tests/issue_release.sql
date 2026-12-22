select obligation_id from {{ ref('fct_obligation_issues') }}
where (recommend_collection and (hold_reason is not null or review_status<>'READY_FOR_REVIEW'))
   or (review_status='HOLD' and hold_reason is null)
{% if var('fixture',false) and var('grace_hours',48)==48 %}
union all
select obligation_id from {{ ref('issue_review_history') }}
where cutoff_at='2025-12-04T00:00:00Z' and (
    (issue_code='unbilled_amount' and obligation_id in ('obligation_B','obligation_D')
     and review_status<>'READY_FOR_REVIEW')
    or (known_at=cutoff_at and issue_code='collection_risk' and review_status<>'HOLD')
    or (known_at='2025-12-07T00:00:00Z' and issue_code='collection_risk' and
        ((obligation_id='obligation_A' and closed_at is null)
          or (obligation_id='obligation_C' and released_at is null))))
{% endif %}
