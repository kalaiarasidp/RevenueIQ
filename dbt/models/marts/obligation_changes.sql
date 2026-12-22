{{ config(materialized='table') }}
with transitions as (
    select t0,t1,obligation_id,in_original_population,phase,
           (prior).obligation_id is not null present_before,
           (current_row).obligation_id is not null present_after,
           -- Absence contributes zero to the book. Unknown prices stay null.
           case when (prior).obligation_id is null then 0 else (prior).expected_paise end e_before,
           case when (current_row).obligation_id is null then 0 else (current_row).expected_paise end e_after,
           coalesce((prior).net_cash_paise,0) p_before,
           coalesce((current_row).net_cash_paise,0) p_after,
           (prior).agreed_price_paise price_before,(current_row).agreed_price_paise price_after,
           (prior).plan_price_version_id price_id_before,(current_row).plan_price_version_id price_id_after,
           (prior).contract_event_id term_before,(current_row).contract_event_id term_after,
           (prior).discount_id discount_before,(current_row).discount_id discount_after,
           (prior).credit_ids credits_before,(current_row).credit_ids credits_after,
           (current_row).discount_paise-(prior).discount_paise discount_delta,
           (current_row).approved_credit_paise-(prior).approved_credit_paise credit_delta,
           ((current_row).renewal+(current_row).anchor::time) at time zone 'UTC' accrued_at,
           (prior).invoice_source_event_ids invoice_events_before,
           (current_row).invoice_source_event_ids invoice_events_after,
           (prior).billed_paise billed_before,(current_row).billed_paise billed_after,
           (prior).run_id run_before,(current_row).run_id run_after
    from {{ ref('int_change_population') }}
    cross join lateral (values ('revision',original,restated),('movement',restated,closing))
        pair(phase,prior,current_row)
), cash as (
    select t0,t1,obligation_id,phase,
        sum(source_cash_paise) filter(where event_type='settled' and phase='revision') late_settlements,
        sum(source_cash_paise) filter(where event_type='settled' and phase='movement') later_payments,
        sum(source_cash_paise) filter(where event_type='refunded') refunds
    from {{ ref('int_change_cash') }}
    cross join lateral (values
        ('revision',not included_s0 and included_s1 and occurred_at<=t0 and received_at>t0 and received_at<=t1),
        ('movement',not included_s1 and included_s2 and occurred_at>t0 and occurred_at<=t1 and received_at<=t1)
    ) change(phase,attributable)
    where attributable group by 1,2,3,4
), changes as (
    select t.*,e_before-p_before gap_before,e_after-p_after gap_after,
           e_after-e_before delta_e,p_after-p_before delta_p,
           case when not present_before and not present_after then 'absent'
                when not present_before then 'entered' when not present_after then 'exited'
                else 'continuing' end membership,
           -- Every component below is signed as a contribution to gap reduction.
           case when not present_before and present_after and accrued_at>t0 and accrued_at<=t1
                     and phase='movement' then -e_after else 0 end new_accrual,
           case when not present_before and present_after and accrued_at<=t0
                     and phase='revision' then -e_after else 0 end late_contract,
           case when present_before and not present_after then e_before else 0 end exited_contract,
           case when present_before and present_after and price_id_before<>price_id_after
                then price_before-price_after else 0 end corrected_term,
           case when discount_before is distinct from discount_after and present_before and present_after
                then discount_delta else 0 end discount_change,
           case when credits_before is distinct from credits_after and present_before and present_after
                then credit_delta else 0 end credit_change,
           coalesce(late_settlements,0) late_settlement,
           coalesce(later_payments,0) later_payment,coalesce(refunds,0) refund,
           case when present_before and not present_after then -p_before else 0 end exited_cash
    from transitions t left join cash using(t0,t1,obligation_id,phase)
), residuals as (
    select *,gap_before-gap_after gap_reduction,
           -delta_e-new_accrual-late_contract-exited_contract-corrected_term
               -discount_change-credit_change unexplained_e,
           delta_p-late_settlement-later_payment-refund-exited_cash unexplained_p
    from changes
)
select *,case when delta_e is null then 'unknown_contract_amount'
              when unexplained_e<>0 or unexplained_p<>0 then 'unexplained'
              else 'explained' end explanation_status
from residuals
