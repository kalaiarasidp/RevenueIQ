{{ config(materialized='incremental',incremental_strategy='append',full_refresh=false) }}
with params as ({{ snapshot_parameters() }}),
orphans as (
    select i.invoice_id,i.obligation_id,i.source_event_id,i.gross-i.credits billed_paise,
           p.cutoff_at,p.known_at,'orphan_invoice' reason
    from {{ ref('stg_invoices') }} i cross join params p
    left join {{ ref('int_obligation_schedule') }} o using(obligation_id,billing_period_start)
    where o.obligation_id is null
)
select * from orphans
{{ new_snapshot() }}
