with snapshots as (
    select t0,t1,obligation_id,cutoff_at,known_at,f as fact
    from {{ ref('int_change_windows') }} w
    join {{ ref('fct_obligation_reconciliation') }} f
      on (cutoff_at,known_at) in ((t0,t0),(t0,t1),(t1,t1))
), s0 as (
    select * from snapshots where cutoff_at=t0 and known_at=t0
), s1 as (
    select * from snapshots where cutoff_at=t0 and known_at=t1
), s2 as (
    select * from snapshots where cutoff_at=t1 and known_at=t1
)
select t0,t1,obligation_id,s0.obligation_id is not null in_original_population,
       s0.fact as original,s1.fact as restated,s2.fact as closing
from s0 full outer join s1 using(t0,t1,obligation_id)
        full outer join s2 using(t0,t1,obligation_id)
