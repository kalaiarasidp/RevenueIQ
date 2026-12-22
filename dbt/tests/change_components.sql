-- Test the two sides separately so offsetting errors cannot hide in the net.
{% for model in ['obligation_changes','what_changed'] %}
select t0,t1,phase,'{{ model }}' as model_name
from {{ ref(model) }}
where delta_p is distinct from late_settlement+later_payment+refund+exited_cash+unexplained_p
   or (delta_e is not null and (
       -delta_e is distinct from new_accrual+late_contract+exited_contract+corrected_term
                                  +discount_change+credit_change+unexplained_e
       or gap_reduction is distinct from delta_p-delta_e
       or gap_reduction is distinct from gap_before-gap_after))
union all
{% endfor %}
select t0,t1,phase,'duplicate obligation'
from {{ ref('obligation_changes') }}
group by t0,t1,phase,obligation_id having count(*)<>1
union all
select a.t0,a.t1,a.phase,'discontinuous bridge'
from {{ ref('what_changed') }} a join {{ ref('what_changed') }} b using(t0,t1,population)
where a.phase='revision' and b.phase='movement'
  and (a.gap_after is distinct from b.gap_before
       or (a.gap_after is not null and a.gap_reduction+b.gap_reduction is distinct from a.gap_before-b.gap_after))
