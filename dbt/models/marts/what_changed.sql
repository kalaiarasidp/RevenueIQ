-- The original population is fixed at S0 for both phases, including exits.
with scopes as (
    select w.*,population,phase
    from {{ ref('int_change_windows') }} w
    cross join (values ('original_population'),('whole_book')) p(population)
    cross join (values ('revision'),('movement')) s(phase)
)
select s.t0,s.t1,population,s.phase,provisional_s0,provisional_s1,provisional_s2,
       count(*) filter(where present_before) obligations_before,
       count(*) filter(where present_after) obligations_after,
       count(*) filter(where membership='entered') entered,
       count(*) filter(where membership='exited') exited,
       count(*) filter(where explanation_status='unknown_contract_amount') unknown_contracts,
       count(*) filter(where explanation_status='unexplained') unexplained_rows,
       {% for field in ['e_before','e_after','p_before','p_after','gap_before','gap_after',
                        'delta_e','delta_p','gap_reduction','new_accrual','late_contract',
                        'exited_contract','corrected_term','discount_change','credit_change',
                        'late_settlement','later_payment','refund','exited_cash','unexplained_e','unexplained_p'] %}
       case when count(c.obligation_id)=count(c.{{ field }}) then coalesce(sum(c.{{ field }}),0) end as {{ field }}
       {{ "," if not loop.last }}
       {% endfor %}
from scopes s left join {{ ref('obligation_changes') }} c on s.t0=c.t0 and s.t1=c.t1 and s.phase=c.phase
    and (s.population='whole_book' or c.in_original_population)
group by s.t0,s.t1,population,s.phase,provisional_s0,provisional_s1,provisional_s2
