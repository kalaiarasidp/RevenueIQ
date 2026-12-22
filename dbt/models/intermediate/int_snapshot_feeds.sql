{{ config(materialized='incremental',incremental_strategy='append',full_refresh=false) }}
with params as ({{ snapshot_parameters() }}),
required(name) as (
    values ('subscription_terms'),('obligations'),('discounts'),('invoices'),('payment_events')
    {% if not var('fixture',false) %},('approved_credits'){% endif %}
    {% if var('separate_refunds',false) %},('refunds'){% endif %}
), latest as (
    select distinct on(source_name) c.* from {{ source('meta','source_checkpoints') }} c cross join params
    where checkpoint_at<=known_at and coalesce(received_at,checkpoint_at)<=known_at
    order by source_name,checkpoint_at desc,source_checkpoint_id desc
), status as (
    select cutoff_at,known_at,name source_name,source_checkpoint_id,checkpoint_at,
           coalesce(feed_status,'missing') feed_status,
           case when event_watermark is not null and received_watermark is not null
                then least(event_watermark,received_watermark) end complete_through
    from required cross join params left join latest on source_name=name
)
select *,feed_status='complete' and complete_through is not null and complete_through>=cutoff_at as complete
from status
{{ new_snapshot() }}
