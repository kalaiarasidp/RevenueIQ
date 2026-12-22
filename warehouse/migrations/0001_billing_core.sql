CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS billing;

CREATE TABLE IF NOT EXISTS meta.ingestion_batches (
    ingestion_batch_id uuid PRIMARY KEY,
    source_name text NOT NULL,
    started_at timestamptz NOT NULL,
    completed_at timestamptz,
    status text NOT NULL CHECK (status IN ('running', 'complete', 'partial', 'failed')),
    CHECK (completed_at IS NULL OR completed_at >= started_at)
);

CREATE TABLE IF NOT EXISTS raw.event_deliveries (
    delivery_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name text NOT NULL,
    raw_delivery_id text NOT NULL,
    source_event_id text,
    event_type text,
    occurred_at timestamptz,
    received_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    payload jsonb NOT NULL,
    parse_status text NOT NULL DEFAULT 'unparsed'
        CHECK (parse_status IN ('unparsed', 'parsed', 'malformed')),
    parse_error text,
    UNIQUE (source_name, raw_delivery_id),
    CHECK ((parse_status = 'malformed') = (parse_error IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS event_deliveries_event_idx
    ON raw.event_deliveries (source_name, source_event_id, received_at);
CREATE INDEX IF NOT EXISTS event_deliveries_batch_idx
    ON raw.event_deliveries (ingestion_batch_id);

CREATE TABLE IF NOT EXISTS meta.source_checkpoints (
    source_checkpoint_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name text NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    checkpoint_at timestamptz NOT NULL,
    event_watermark timestamptz,
    received_watermark timestamptz,
    feed_status text NOT NULL CHECK (feed_status IN ('complete', 'stale', 'incomplete', 'failed')),
    details text,
    UNIQUE (source_name, ingestion_batch_id),
    CHECK (event_watermark IS NULL OR event_watermark <= checkpoint_at),
    CHECK (received_watermark IS NULL OR received_watermark <= checkpoint_at)
);

CREATE INDEX IF NOT EXISTS source_checkpoints_latest_idx
    ON meta.source_checkpoints (source_name, checkpoint_at DESC);

CREATE TABLE IF NOT EXISTS billing.customers (
    customer_id text PRIMARY KEY,
    created_at timestamptz NOT NULL,
    synthetic_record boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS billing.plans (
    plan_id text PRIMARY KEY,
    plan_name text NOT NULL
);

CREATE TABLE IF NOT EXISTS billing.subscriptions (
    subscription_id text PRIMARY KEY,
    customer_id text NOT NULL REFERENCES billing.customers,
    created_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS billing.subscription_history (
    subscription_version_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subscription_id text NOT NULL REFERENCES billing.subscriptions,
    customer_id text NOT NULL REFERENCES billing.customers,
    plan_id text NOT NULL REFERENCES billing.plans,
    status text NOT NULL CHECK (status IN ('active', 'cancelled', 'paused')),
    valid_during daterange NOT NULL,
    recorded_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    revision integer NOT NULL CHECK (revision > 0),
    supersedes_version_id bigint REFERENCES billing.subscription_history,
    UNIQUE (subscription_id, revision),
    CHECK (NOT isempty(valid_during) AND lower_inc(valid_during) AND NOT upper_inc(valid_during))
);

CREATE INDEX IF NOT EXISTS subscription_history_customer_period_idx
    ON billing.subscription_history USING gist (customer_id, valid_during);
CREATE INDEX IF NOT EXISTS subscription_history_subscription_period_idx
    ON billing.subscription_history USING gist (subscription_id, valid_during);

CREATE TABLE IF NOT EXISTS billing.plan_price_versions (
    plan_price_version_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    plan_id text NOT NULL REFERENCES billing.plans,
    price_paise bigint NOT NULL CHECK (price_paise >= 0),
    currency char(3) NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
    valid_during daterange NOT NULL,
    recorded_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    revision integer NOT NULL CHECK (revision > 0),
    supersedes_version_id bigint REFERENCES billing.plan_price_versions,
    UNIQUE (plan_id, revision),
    CHECK (NOT isempty(valid_during) AND lower_inc(valid_during) AND NOT upper_inc(valid_during))
);

CREATE INDEX IF NOT EXISTS plan_price_effective_idx
    ON billing.plan_price_versions USING gist (plan_id, valid_during);

CREATE TABLE IF NOT EXISTS billing.billing_periods (
    billing_period_start date PRIMARY KEY,
    billing_period_end date NOT NULL,
    CHECK (billing_period_start = date_trunc('month', billing_period_start)::date),
    CHECK (billing_period_end = (billing_period_start + interval '1 month')::date)
);

CREATE TABLE IF NOT EXISTS billing.obligations (
    obligation_id text PRIMARY KEY,
    subscription_id text NOT NULL REFERENCES billing.subscriptions,
    billing_period_start date NOT NULL REFERENCES billing.billing_periods,
    plan_id text NOT NULL REFERENCES billing.plans,
    plan_price_version_id bigint NOT NULL REFERENCES billing.plan_price_versions,
    agreed_price_paise bigint NOT NULL CHECK (agreed_price_paise >= 0),
    currency char(3) NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
    due_at timestamptz NOT NULL,
    recorded_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    UNIQUE (subscription_id, billing_period_start),
    UNIQUE (obligation_id, billing_period_start)
);

CREATE INDEX IF NOT EXISTS obligations_period_subscription_idx
    ON billing.obligations (billing_period_start, subscription_id);

CREATE TABLE IF NOT EXISTS billing.discounts (
    discount_id text PRIMARY KEY,
    subscription_id text NOT NULL REFERENCES billing.subscriptions,
    valid_during daterange NOT NULL,
    amount_paise bigint NOT NULL CHECK (amount_paise >= 0),
    approved boolean NOT NULL,
    recorded_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    revision integer NOT NULL CHECK (revision > 0),
    supersedes_discount_id text REFERENCES billing.discounts,
    CHECK (NOT isempty(valid_during) AND lower_inc(valid_during) AND NOT upper_inc(valid_during)),
    UNIQUE (discount_id, revision)
);

CREATE INDEX IF NOT EXISTS discounts_subscription_period_idx
    ON billing.discounts USING gist (subscription_id, valid_during);

CREATE TABLE IF NOT EXISTS billing.obligation_discounts (
    obligation_id text NOT NULL REFERENCES billing.obligations,
    discount_id text NOT NULL REFERENCES billing.discounts,
    amount_paise bigint NOT NULL CHECK (amount_paise >= 0),
    recorded_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    PRIMARY KEY (obligation_id, discount_id)
);

CREATE TABLE IF NOT EXISTS billing.approved_credits (
    credit_id text PRIMARY KEY,
    obligation_id text NOT NULL REFERENCES billing.obligations,
    amount_paise bigint NOT NULL CHECK (amount_paise >= 0),
    approval_reference text NOT NULL,
    approved_at timestamptz NOT NULL,
    recorded_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    revision integer NOT NULL CHECK (revision > 0),
    supersedes_credit_id text REFERENCES billing.approved_credits,
    UNIQUE (credit_id, revision)
);

CREATE INDEX IF NOT EXISTS approved_credits_obligation_idx
    ON billing.approved_credits (obligation_id);

CREATE TABLE IF NOT EXISTS billing.invoices (
    invoice_id text PRIMARY KEY,
    obligation_id text NOT NULL,
    billing_period_start date NOT NULL,
    issued_at timestamptz NOT NULL,
    due_at timestamptz NOT NULL,
    total_paise bigint NOT NULL CHECK (total_paise >= 0),
    currency char(3) NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
    source_event_id text NOT NULL,
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    FOREIGN KEY (obligation_id, billing_period_start)
        REFERENCES billing.obligations (obligation_id, billing_period_start),
    UNIQUE (source_event_id, event_type)
);

CREATE INDEX IF NOT EXISTS invoices_obligation_period_idx
    ON billing.invoices (obligation_id, billing_period_start);

CREATE TABLE IF NOT EXISTS billing.invoice_credits (
    invoice_credit_id text PRIMARY KEY,
    invoice_id text NOT NULL REFERENCES billing.invoices,
    credit_amount_paise bigint NOT NULL CHECK (credit_amount_paise >= 0),
    source_event_id text NOT NULL,
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    UNIQUE (source_event_id)
);

CREATE TABLE IF NOT EXISTS billing.payment_events (
    payment_event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    provider_name text NOT NULL,
    source_event_id text NOT NULL,
    provider_settlement_id text,
    invoice_id text REFERENCES billing.invoices,
    event_type text NOT NULL CHECK (event_type IN
        ('attempted', 'authorized', 'failed', 'settled', 'reversed', 'refunded')),
    amount_paise bigint NOT NULL CHECK (amount_paise >= 0),
    currency char(3) NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
    related_payment_event_id bigint REFERENCES billing.payment_events,
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    UNIQUE (provider_name, source_event_id),
    CHECK ((event_type = 'settled') = (provider_settlement_id IS NOT NULL)),
    CHECK ((event_type IN ('reversed', 'refunded')) = (related_payment_event_id IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS payment_settlement_once_idx
    ON billing.payment_events (provider_name, provider_settlement_id)
    WHERE event_type = 'settled';
CREATE INDEX IF NOT EXISTS payment_events_invoice_occurred_idx
    ON billing.payment_events (invoice_id, occurred_at)
    WHERE invoice_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS payment_events_related_idx
    ON billing.payment_events (related_payment_event_id)
    WHERE related_payment_event_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS billing.product_activity (
    product_activity_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id text NOT NULL REFERENCES billing.customers,
    subscription_id text REFERENCES billing.subscriptions,
    source_name text NOT NULL,
    source_event_id text NOT NULL,
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    ingestion_batch_id uuid NOT NULL REFERENCES meta.ingestion_batches,
    activity jsonb NOT NULL,
    UNIQUE (source_name, source_event_id)
);

CREATE INDEX IF NOT EXISTS product_activity_customer_occurred_idx
    ON billing.product_activity (customer_id, occurred_at);

CREATE OR REPLACE FUNCTION billing.next_renewal_date(anchor_date date, cycle_number integer)
RETURNS date
LANGUAGE sql
IMMUTABLE
STRICT
AS $$
    WITH months AS (
        SELECT date_trunc('month', anchor_date) + make_interval(months => cycle_number) AS month_start,
               date_trunc('month', anchor_date) + make_interval(months => cycle_number + 1)
                   - interval '1 day' AS month_end,
               anchor_date = (date_trunc('month', anchor_date) + interval '1 month - 1 day')::date AS anchor_is_month_end
    )
    SELECT CASE
        WHEN cycle_number < 0 THEN NULL
        WHEN anchor_is_month_end THEN month_end::date
        ELSE (month_start + make_interval(
            days => least(extract(day FROM anchor_date)::integer,
                          extract(day FROM month_end)::integer) - 1
        ))::date
    END
    FROM months
$$;

CREATE OR REPLACE FUNCTION billing.reject_history_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'append-only history: insert a new revision instead of changing %', TG_TABLE_NAME;
END
$$;

CREATE TRIGGER subscription_history_immutable
    BEFORE UPDATE OR DELETE ON billing.subscription_history
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER plan_price_versions_immutable
    BEFORE UPDATE OR DELETE ON billing.plan_price_versions
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER discounts_immutable
    BEFORE UPDATE OR DELETE ON billing.discounts
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER approved_credits_immutable
    BEFORE UPDATE OR DELETE ON billing.approved_credits
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER payment_events_immutable
    BEFORE UPDATE OR DELETE ON billing.payment_events
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER obligations_immutable
    BEFORE UPDATE OR DELETE ON billing.obligations
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER invoices_immutable
    BEFORE UPDATE OR DELETE ON billing.invoices
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER invoice_credits_immutable
    BEFORE UPDATE OR DELETE ON billing.invoice_credits
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER obligation_discounts_immutable
    BEFORE UPDATE OR DELETE ON billing.obligation_discounts
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER product_activity_immutable
    BEFORE UPDATE OR DELETE ON billing.product_activity
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER source_deliveries_immutable
    BEFORE UPDATE OR DELETE ON raw.event_deliveries
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
CREATE TRIGGER source_checkpoints_immutable
    BEFORE UPDATE OR DELETE ON meta.source_checkpoints
    FOR EACH ROW EXECUTE FUNCTION billing.reject_history_mutation();
