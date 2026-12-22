with params as ({{ snapshot_parameters() }}),
lines as (
    select invoice_id,sum(amount_paise) gross,count(*) line_count
    from {{ source('billing','invoice_lines') }} cross join params
    where occurred_at<=cutoff_at and received_at<=known_at group by invoice_id
), credits as (
    select invoice_id,sum(credit_amount_paise) credits
    from {{ source('billing','invoice_credits') }} cross join params
    where occurred_at<=cutoff_at and received_at<=known_at group by invoice_id
)
select i.*,coalesce(l.gross,i.total_paise) gross,coalesce(l.line_count,0) line_count,
       coalesce(c.credits,0) credits
from {{ source('billing','invoices') }} i cross join params
left join lines l using(invoice_id) left join credits c using(invoice_id)
where i.occurred_at<=cutoff_at and i.issued_at<=cutoff_at and i.received_at<=known_at
