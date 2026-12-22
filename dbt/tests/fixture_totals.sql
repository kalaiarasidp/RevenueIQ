{% if var('fixture',false) %}
with params as ({{ snapshot_parameters() }}),
expected(cutoff_at,known_at,p,o,gap) as (
    values ('2025-12-04T00:00:00Z'::timestamptz,'2025-12-04T00:00:00Z'::timestamptz,170000,160000,190000),
           ('2025-12-04T00:00:00Z','2025-12-07T00:00:00Z',270000,60000,90000),
           ('2025-12-07T00:00:00Z','2025-12-07T00:00:00Z',330000,0,30000)
)
select p,o,gap from expected join params using(cutoff_at,known_at)
left join {{ ref('fct_obligation_reconciliation') }} using(cutoff_at,known_at)
group by p,o,gap
having count(obligation_id)<>6 or sum(expected_paise)<>360000 or sum(billed_paise)<>300000
    or sum(net_cash_paise)<>p or sum(underbilling_paise)<>60000 or sum(overbilling_paise)<>0
    or sum(outstanding_paise)<>o or sum(excess_cash_paise)<>30000 or sum(bridge_lhs_paise)<>gap
{% else %}
select 1 where false
{% endif %}
