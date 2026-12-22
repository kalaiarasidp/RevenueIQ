{{ config(materialized='incremental', incremental_strategy='append', full_refresh=false) }}
with params as ({{ snapshot_parameters() }}),
visible as (
    select distinct on(provider_name,source_event_id) p.*,cutoff_at,known_at
    from {{ source('billing','payment_events') }} p cross join params
    where occurred_at<=cutoff_at and received_at<=known_at
    order by provider_name,source_event_id,received_at,payment_event_id
), mapped as (
    select v.*,c.payment_event_id charge_id,c.invoice_id charge_invoice,c.disputed charge_disputed,
        case when v.event_type='refunded' then c.invoice_id else v.invoice_id end matched_invoice,
        case when v.event_type='settled' then v.provider_settlement_id
             when v.event_type='refunded' then coalesce(v.refund_id,v.source_event_id)
             else v.source_event_id end transaction_id
    from visible v left join visible c on c.payment_event_id=v.related_payment_event_id
        and c.provider_name=v.provider_name and c.event_type='settled'
), ranked as (
    select *,row_number() over(partition by provider_name,event_type,transaction_id
        order by received_at,payment_event_id) seq,
        min(row(amount_paise,matched_invoice,charge_id)::text) over w <>
        max(row(amount_paise,matched_invoice,charge_id)::text) over w as conflict
    from mapped window w as (partition by provider_name,event_type,transaction_id)
), classified as (
    select r.*,i.obligation_id,
        case when seq>1 then 0 when r.event_type='settled' then amount_paise
             when r.event_type='refunded' then -amount_paise else 0 end source_cash_paise,
        case when conflict then 'conflicting_notification'
             when seq>1 then 'repeated_notification'
             when r.disputed or charge_disputed then 'disputed'
             when r.event_type='refunded' and charge_id is null then 'missing_original_charge'
             when r.event_type='refunded' and r.invoice_id is not null and r.invoice_id is distinct from charge_invoice
                  then 'ambiguous_refund'
             when matched_invoice is null then 'unmatched_invoice'
             when i.invoice_id is null then 'invoice_not_visible'
             when o.obligation_id is null then 'orphan_invoice'
             when o.expected_paise is null then o.exception_reason
        end exclusion_reason
    from ranked r left join {{ ref('stg_invoices') }} i on i.invoice_id=r.matched_invoice
    left join {{ ref('int_obligation_schedule') }} o
        on o.obligation_id=i.obligation_id and o.billing_period_start=i.billing_period_start
)
select *, '{{ invocation_id }}' run_id from classified
{{ new_snapshot() }}
{% if is_incremental() and execute %}
  {% set fact = adapter.get_relation(database=this.database, schema=this.schema, identifier='fct_obligation_reconciliation') %}
  {% if fact %}
    and not exists (select from {{ fact }} f join params using(cutoff_at,known_at))
  {% endif %}
{% endif %}
