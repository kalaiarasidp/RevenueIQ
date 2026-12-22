{{ config(materialized='table') }}
with params as ({{ snapshot_parameters() }}),
history as ({{ current_versions('subscription_history','subscription_version_id','supersedes_version_id') }}),
prices as ({{ current_versions('plan_price_versions','plan_price_version_id','supersedes_version_id') }}),
discounts as ({{ current_versions('discounts','discount_id','supersedes_discount_id') }}),
credits as ({{ current_versions('approved_credits','credit_id','supersedes_credit_id','a.approved_at <= t.cutoff_at') }}),
contracts as (
    select subscription_id,customer_id,coalesce(anniversary_at,created_at) at time zone 'UTC' anchor,
           cutoff_at,known_at
    from {{ source('billing','subscriptions') }} cross join params where created_at<=known_at
), months as (
    select c.*, m::date billing_period_start,
           billing.next_renewal_date(anchor::date,(ordinal-1)::int) renewal
    from contracts c cross join lateral generate_series(date_trunc('month',anchor),
        cutoff_at at time zone 'UTC',interval '1 month') with ordinality as g(m,ordinal)
), schedule as (
    -- Recover the source key without depending on the scheduler for eligibility.
    select m.*,coalesce(o.obligation_id,'derived/'||m.subscription_id||'/'||m.billing_period_start) obligation_id,
           coalesce(o.due_at,(renewal+anchor::time) at time zone 'UTC') due_at
    from months m left join {{ source('billing','obligations') }} o
      on o.subscription_id=m.subscription_id and o.billing_period_start=m.billing_period_start
     and o.recorded_at<=m.known_at and (o.occurred_at is null or o.occurred_at<=m.cutoff_at)
    where (renewal+anchor::time) at time zone 'UTC' <= m.cutoff_at
), terms as (
    select s.obligation_id,count(h.subscription_version_id) term_count,
           min(h.subscription_version_id) subscription_version_id,min(h.source_event_id) contract_event_id,
           min(h.status) status,min(h.plan_id) plan_id
    from schedule s left join history h on h.subscription_id=s.subscription_id and h.valid_during @> s.renewal
    group by 1
), rates as (
    select s.obligation_id,count(p.plan_price_version_id) price_count,
           case when count(*)=1 then min(p.price_paise) end agreed_price_paise,
           case when count(*)=1 then min(p.plan_price_version_id) end plan_price_version_id
    from schedule s join terms t using(obligation_id)
    left join prices p on p.plan_id=t.plan_id and p.valid_during @> s.renewal group by 1
), offers as (
    select s.obligation_id,count(*) filter(where d.valid_during @> s.renewal) discount_count,
           min(d.amount_paise) filter(where d.valid_during @> s.renewal) amount,
           min(d.discount_id) filter(where d.valid_during @> s.renewal) discount_id,
           string_agg(d.source_event_id,',' order by d.discount_id) discount_events,
           bool_or(upper(d.valid_during)=s.renewal) expired_at_renewal
    from schedule s join discounts d on d.subscription_id=s.subscription_id and d.approved
      and (d.valid_during @> s.renewal or upper(d.valid_during)=s.renewal) group by 1
), adjustments as (
    select obligation_id,sum(amount_paise) credit,string_agg(credit_id,',' order by credit_id) credit_ids
    from credits group by 1
), invoices as (
    select obligation_id,billing_period_start,count(*) invoice_count,sum(line_count) line_count,
           sum(gross) invoice_gross_paise,sum(credits) invoice_credit_paise,
           min(invoice_id) invoice_source_id,string_agg(source_event_id,',' order by invoice_id) invoice_source_event_ids,
           min(due_at) invoice_due_at,count(distinct due_at) due_count
    from {{ ref('stg_invoices') }} group by 1,2
), resolved as (
    select s.*,t.plan_id,t.contract_event_id,t.subscription_version_id,r.plan_price_version_id,
           r.agreed_price_paise,d.discount_events,d.expired_at_renewal,d.discount_id,
           coalesce(d.amount,0) discount_paise,coalesce(a.credit,0) approved_credit_paise,a.credit_ids,
           i.invoice_source_id,i.invoice_source_event_ids,i.invoice_gross_paise,i.invoice_due_at,
           coalesce(i.invoice_count,0) invoice_count,i.line_count,coalesce(i.invoice_credit_paise,0) invoice_credit_paise,
           coalesce(i.invoice_gross_paise-i.invoice_credit_paise,0) billed_paise,
           case when t.term_count=0 then 'missing_subscription_history'
                when t.term_count>1 then 'overlapping_terms'
                when r.price_count=0 then 'missing_price'
                when r.price_count>1 then 'overlapping_prices'
                when d.discount_count>1 then 'conflicting_discounts'
                when i.due_count>1 then 'ambiguous_due_time'
                when i.invoice_count is null then 'missing_invoice' else 'valid' end exception_reason
    from schedule s join terms t using(obligation_id) join rates r using(obligation_id)
    left join offers d using(obligation_id) left join adjustments a using(obligation_id)
    left join invoices i using(obligation_id,billing_period_start)
    where t.status='active' or t.term_count>1
       or (t.term_count=0 and exists (
           select from {{ source('billing','obligations') }} o
           where o.obligation_id=s.obligation_id and o.recorded_at<=s.known_at and (o.occurred_at is null or o.occurred_at<=s.cutoff_at)))
)
select *,case when exception_reason in ('valid','missing_invoice')
              then agreed_price_paise-discount_paise-approved_credit_paise end expected_paise
from resolved
