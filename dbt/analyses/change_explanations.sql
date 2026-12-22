-- Inspect the source versions behind changes to E, including simultaneous cash changes.
select phase,obligation_id,in_original_population,membership,explanation_status,
       e_before,e_after,delta_e,p_before,p_after,delta_p,gap_reduction,
       accrued_at,term_before,term_after,price_id_before,price_id_after,
       price_before,price_after,discount_before,discount_after,credits_before,credits_after,
       invoice_events_before,invoice_events_after,billed_before,billed_after,
       new_accrual,late_contract,corrected_term,discount_change,credit_change,
       late_settlement,later_payment,refund,exited_contract,exited_cash,
       unexplained_e,unexplained_p,run_before,run_after
from analytics.obligation_changes
where t0='2025-12-04T00:00:00Z' and t1='2025-12-07T00:00:00Z'
  and (membership in ('entered','exited') or delta_e is distinct from 0 or delta_p<>0
       or late_settlement<>0 or later_payment<>0 or refund<>0
       or corrected_term<>0 or discount_change<>0 or credit_change<>0)
order by case phase when 'revision' then 1 else 2 end,obligation_id;
