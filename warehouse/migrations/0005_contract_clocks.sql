-- Legacy rows have only a recorded time and a business validity range.
alter table billing.subscription_history add column occurred_at timestamptz;
alter table billing.plan_price_versions add column occurred_at timestamptz;
alter table billing.discounts add column occurred_at timestamptz;
alter table billing.obligations add column occurred_at timestamptz;
create index payment_refund_lookup on billing.payment_events(provider_name,refund_id)
    where refund_id is not null;
create trigger immutable_customer before update or delete on billing.customers
    for each row execute function billing.reject_history_mutation();
create trigger immutable_plan before update or delete on billing.plans
    for each row execute function billing.reject_history_mutation();
