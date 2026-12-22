{% if var('fixture', false) %}
with expected as (
    select * from (values
        ('revision',190000,90000,100000,0),
        ('movement',90000,30000,0,60000)
    ) v(phase,g0,g1,late,later)
    cross join (values ('original_population'),('whole_book')) p(population)
)
select e.* from expected e
left join {{ ref('what_changed') }} r on r.phase=e.phase and r.population=e.population
    and r.t0='2025-12-04T00:00:00Z' and r.t1='2025-12-07T00:00:00Z'
where exists (select from {{ ref('int_change_windows') }}
              where t0='2025-12-04T00:00:00Z' and t1='2025-12-07T00:00:00Z')
  and (r.gap_before,r.gap_after,r.late_settlement,r.later_payment,r.delta_e,r.unexplained_rows)
      is distinct from (e.g0,e.g1,e.late,e.later,0,0)
{% else %}
select 1 where false
{% endif %}
