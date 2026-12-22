-- The persisted feed snapshots also identify reports with no eligible obligations.
with snapshots as (
    select cutoff_at,known_at,bool_or(not complete) provisional
    from {{ ref('int_snapshot_feeds') }} group by 1,2
)
select a.cutoff_at t0,c.cutoff_at t1,
       a.provisional provisional_s0,b.provisional provisional_s1,c.provisional provisional_s2
from snapshots b
join snapshots a on a.cutoff_at=b.cutoff_at and a.known_at=a.cutoff_at
join snapshots c on c.cutoff_at=b.known_at and c.known_at=c.cutoff_at
where b.cutoff_at<b.known_at
