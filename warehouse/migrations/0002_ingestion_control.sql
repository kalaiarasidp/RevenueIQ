CREATE SCHEMA IF NOT EXISTS staging;

CREATE TABLE IF NOT EXISTS meta.ingested_files (
    source_name text NOT NULL,
    file_sha256 char(64) NOT NULL,
    file_name text NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    row_count integer NOT NULL CHECK (row_count >= 0),
    new_records integer NOT NULL CHECK (new_records >= 0),
    redeliveries integer NOT NULL CHECK (redeliveries >= 0),
    rejects integer NOT NULL CHECK (rejects >= 0),
    elapsed_ms bigint NOT NULL CHECK (elapsed_ms >= 0),
    loaded_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (source_name, file_sha256)
);

CREATE TABLE IF NOT EXISTS meta.ingestion_rejects (
    reject_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    source_name text NOT NULL,
    file_name text NOT NULL,
    row_number integer NOT NULL CHECK (row_number > 0),
    reason_code text NOT NULL,
    raw_record jsonb NOT NULL,
    rejected_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ingestion_rejects_batch_idx
    ON meta.ingestion_rejects (ingestion_batch_id, reason_code);

CREATE TABLE IF NOT EXISTS staging.payment_events (
    load_id uuid NOT NULL,
    file_name text NOT NULL,
    row_number integer NOT NULL,
    raw_record jsonb NOT NULL,
    provider_name text,
    source_event_id text,
    provider_settlement_id text,
    invoice_id text,
    event_type text,
    amount_paise bigint,
    currency char(3),
    occurred_at timestamptz,
    received_at timestamptz,
    ingestion_batch_id uuid,
    PRIMARY KEY (load_id, file_name, row_number)
);
