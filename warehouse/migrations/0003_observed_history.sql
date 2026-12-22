-- Existing recorded_at fields are the knowledge clock for contract data.
alter table billing.subscriptions add column anniversary_at timestamptz;
alter table billing.subscription_history add column source_event_id text;
alter table billing.plan_price_versions add column source_event_id text;
alter table billing.discounts add column source_event_id text;
alter table billing.payment_events add column refund_id text;
alter table billing.payment_events add column disputed boolean not null default false;
alter table meta.source_checkpoints add column received_at timestamptz;
alter table raw.event_deliveries add column raw_text text;
create table billing.invoice_lines (
    line_id text primary key,
    invoice_id text not null references billing.invoices,
    amount_paise bigint not null check (amount_paise >= 0),
    occurred_at timestamptz not null,
    received_at timestamptz not null,
    ingestion_batch_id uuid not null references meta.ingestion_batches
);
create index invoice_lines_invoice_idx on billing.invoice_lines(invoice_id);
create index invoice_credits_invoice_idx on billing.invoice_credits(invoice_id);
create trigger invoice_lines_immutable before update or delete on billing.invoice_lines
    for each row execute function billing.reject_history_mutation();
create trigger subscriptions_immutable before update or delete on billing.subscriptions
    for each row execute function billing.reject_history_mutation();

-- The loader has no server file access or authority to change existing facts.
do $$
begin
    if not exists (select from pg_roles where rolname='revenueiq_ingest') then
        create role revenueiq_ingest nologin;
    end if;
end $$;
grant revenueiq_ingest to current_user;
grant usage on schema billing, raw, meta, staging to revenueiq_ingest;
grant select,insert on all tables in schema billing,raw to revenueiq_ingest;
grant select,insert on meta.ingestion_batches,meta.ingested_files,meta.ingestion_rejects,
    meta.source_checkpoints to revenueiq_ingest;
grant update (status,completed_at) on meta.ingestion_batches to revenueiq_ingest;
grant usage on all sequences in schema billing,raw,meta to revenueiq_ingest;
