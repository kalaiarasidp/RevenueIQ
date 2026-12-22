-- Change these two UTC dates to select another complete comparison.
select population,phase,gap_before/100.0 gap_before_inr,gap_after/100.0 gap_after_inr,
       gap_reduction/100.0 reduction_inr,delta_e/100.0 change_in_e_inr,delta_p/100.0 change_in_p_inr,
       late_settlement/100.0 late_information_inr,later_payment/100.0 later_payments_inr,
       refund/100.0 refund_effect_inr,new_accrual/100.0 new_accrual_effect_inr,
       corrected_term/100.0 corrected_term_effect_inr,late_contract/100.0 late_contract_effect_inr,
       discount_change/100.0 discount_effect_inr,credit_change/100.0 credit_effect_inr,
       (exited_contract+exited_cash)/100.0 exit_effect_inr,
       unexplained_e/100.0 unexplained_e_effect_inr,unexplained_p/100.0 unexplained_p_effect_inr,
       unknown_contracts,unexplained_rows,provisional_s0,provisional_s1,provisional_s2
from analytics.what_changed
where t0='2025-12-04T00:00:00Z' and t1='2025-12-07T00:00:00Z'
order by population,case phase when 'revision' then 1 else 2 end;
