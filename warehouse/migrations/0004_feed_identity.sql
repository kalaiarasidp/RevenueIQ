alter table meta.source_checkpoints
    drop constraint source_checkpoints_source_name_ingestion_batch_id_key,
    add unique(source_name,ingestion_batch_id,checkpoint_at);

create table meta.observed_records (
    feed text not null,
    record_key text not null,
    payload jsonb not null,
    ingestion_batch_id uuid not null references meta.ingestion_batches,
    primary key(feed,record_key)
);
grant select,insert on meta.observed_records to revenueiq_ingest;
