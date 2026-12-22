# PostgreSQL source-to-target model

Schema definitions live in numbered SQL files under `warehouse/migrations`. The migration runner records each migration's SHA-256 checksum and refuses edits to an applied migration. Add a new numbered file for later changes. A PostgreSQL advisory transaction lock serializes concurrent runs. The default target is `billing_test`. The explicit `--target dev` option requires `billing_dev`.

## Relationship diagram

```mermaid
erDiagram
    CUSTOMERS ||--o{ SUBSCRIPTION_HISTORY : has
    CUSTOMERS ||--o{ SUBSCRIPTIONS : owns
    SUBSCRIPTIONS ||--o{ SUBSCRIPTION_HISTORY : versions
    PLANS ||--o{ SUBSCRIPTION_HISTORY : selects
    PLANS ||--o{ PLAN_PRICE_VERSIONS : priced_by
    SUBSCRIPTIONS ||--o{ OBLIGATIONS : schedules
    INVOICES ||--o{ INVOICE_LINES : contains
    BILLING_PERIODS ||--o{ OBLIGATIONS : schedules
    PLANS ||--o{ OBLIGATIONS : priced_as
    PLAN_PRICE_VERSIONS ||--o{ OBLIGATIONS : snapshots_price
    SUBSCRIPTIONS ||--o{ DISCOUNTS : eligible_for
    DISCOUNTS ||--o{ OBLIGATION_DISCOUNTS : applied_as
    OBLIGATIONS ||--o{ OBLIGATION_DISCOUNTS : receives
    OBLIGATIONS ||--o{ APPROVED_CREDITS : credited_by
    OBLIGATIONS ||--o{ INVOICES : may_issue
    BILLING_PERIODS ||--o{ INVOICES : shares_period_key
    INVOICES ||--o{ INVOICE_CREDITS : reduced_by
    INVOICES o|--o{ PAYMENT_EVENTS : receives_attempts
    PAYMENT_EVENTS o|--o{ PAYMENT_EVENTS : reversal_or_refund_of
    CUSTOMERS ||--o{ PRODUCT_ACTIVITY : generates
    INGESTION_BATCHES ||--o{ EVENT_DELIVERIES : contains
    INGESTION_BATCHES ||--o{ SOURCE_CHECKPOINTS : reports
    INGESTION_BATCHES ||--o{ OBLIGATIONS : records
    INGESTION_BATCHES ||--o{ PAYMENT_EVENTS : records

    CUSTOMERS {
        text customer_id PK
    }
    BILLING_PERIODS {
        date billing_period_start PK
        date billing_period_end
    }
    OBLIGATIONS {
        text obligation_id PK
        text subscription_id
        date billing_period_start FK
        bigint agreed_price_paise
    }
    INVOICES {
        text invoice_id PK
        text obligation_id FK
        date billing_period_start FK
        bigint total_paise
    }
    PAYMENT_EVENTS {
        bigint payment_event_id PK
        text source_event_id
        text provider_settlement_id
        text invoice_id FK
        text event_type
    }
```

## Source-to-target mapping

| Source record | Curated target | Mapping and retention |
| --- | --- | --- |
| CRM customer | `billing.customers` | Stable synthetic `customer_id`; customer history comes through subscription versions. |
| Subscription identity and lifecycle | `billing.subscriptions`, `billing.subscription_history` | Stable subscription identity links to a customer. Each lifecycle change is an append-only version with plan, status, half-open `valid_during`, `recorded_at`, revision, and optional superseded version. Never overwrite prior versions. |
| Plan catalog and price schedule | `billing.plans`, `billing.plan_price_versions` | Price versions use INR paise, half-open `valid_during`, recorded time, revision, and supersession link. Select the applicable version for a period and report cutoff. |
| Billing scheduler | `billing.billing_periods`, `billing.obligations` | Period key is the first day of the month. The obligation is scheduled even when no invoice is created. Unique `(subscription_id, billing_period_start)` prevents duplicate monthly obligations. |
| Discount/concession source | `billing.discounts`, `billing.obligation_discounts` | Preserve approved status, validity interval, revision and the amount actually allocated to an obligation. Invalid/unapproved records remain evidence and do not reduce E. |
| Credit approval source | `billing.approved_credits` | Keep each authorized credit as a separate amount and revision with its approval reference. |
| Invoice system | `billing.invoices`, `billing.invoice_lines`, `billing.invoice_credits` | Invoice references the obligation and the same `billing_period_start`. An absent invoice on a complete feed leaves the obligation in scope. The CSV loader represents a header total as a single line. Where lines are available, sum them once per invoice before subtracting invoice credits. Invoice credits are separate events. |
| Payment provider webhook | `raw.event_deliveries`, then `billing.payment_events` | Each transport delivery has its own `delivery_id`/`raw_delivery_id`. Business deduplication uses `(provider_name, source_event_id)`. Settlement identity is separate and unique for settled events by `(provider_name, provider_settlement_id)`. |
| Product events | `raw.event_deliveries`, then `billing.product_activity` | Keep event type, source event ID, occurred/received times, batch, and JSON activity. Product activity is not payment evidence. |
| Feed control files or API watermark | `meta.ingestion_batches`, `meta.source_checkpoints` | Append one checkpoint per source and batch with event/received watermarks and complete/stale/incomplete/failed status. |

Malformed CSV rows and invalid references are retained as JSON in `meta.ingestion_rejects` with batch, file, row and reason. Parsed webhooks additionally retain their raw payloads. Do not coalesce a raw delivery ID with its source business event ID. Repeated deliveries for one webhook retain separate raw rows while mapping to the same business event ID in curated payments.

`occurred_at`, `received_at`, `recorded_at`, and checkpoint timestamps are `timestamptz`; producers should send UTC. All money columns use nonnegative integer paise in INR. Refunds and reversals are separate payment events linked to the original event. Only settled events require a provider settlement ID; a partial unique index rejects reuse of one provider settlement ID for a second charge.

## Period boundary and version policy

The stable billing-period key is the first calendar date of the monthly period. It is stored in `billing.billing_periods.billing_period_start` and copied to every obligation and invoice; a composite foreign key enforces that an invoice uses its obligation's period. The period end is the first day of the next month, so period coverage is `[start, end)`.

Renewal cadence is anchored to `anniversary_at` in UTC, with creation time as a legacy fallback. If the anchor is the last day of a month, every renewal is the last day of its target month. Otherwise use the same day when it exists, or the last day when it does not. For a January 31, 2025 anchor the expected dates are January 31, February 28, and March 31. `billing.next_renewal_date(anchor_date, cycle_number)` implements this rule and the migration runner verifies the two next dates in PostgreSQL.

Price and subscription history use half-open `daterange` intervals `[valid_from, valid_to)`. Their rows are immutable: corrections are new revisions linked with `supersedes_version_id`, not edits. Use business validity at the renewal date and event time through cutoff. Restrict recorded time to known_at and exclude versions superseded by a visible correction. Multiple remaining effective terms are exceptions. Database triggers reject updates/deletes on history, obligations, invoices, credits, payment events, product activity, raw deliveries, and source checkpoints.

## Primary keys, joins, and expected cardinality

| Tables | Primary keys in the same order |
| --- | --- |
| customers, subscriptions, plans | customer_id, subscription_id, plan_id |
| subscription_history, plan_price_versions | subscription_version_id, plan_price_version_id |
| billing_periods, obligations | billing_period_start, obligation_id |
| discounts, approved_credits | discount_id, credit_id |
| obligation_discounts | (obligation_id, discount_id) |
| invoices, invoice_lines, invoice_credits | invoice_id, line_id, invoice_credit_id |
| payment_events, product_activity | payment_event_id, product_activity_id |
| event_deliveries, ingestion_batches, source_checkpoints | delivery_id, ingestion_batch_id, source_checkpoint_id |
| ingested_files, observed_records, ingestion_rejects | (source_name, file_sha256), (feed, record_key), reject_id |
| reconciliation fact | (cutoff_at, known_at, obligation_id), tested by dbt |


| Join | Expected cardinality | Safe join key |
| --- | --- | --- |
| customer to subscription history | 1 to many | `customer_id` |
| subscription-period obligation to plan price | many obligations to one selected price version | Resolve one version effective at renewal and known at cutoff before join; do not join all price revisions. |
| obligation to discounts | 1 to many | `obligation_id`; aggregate valid allocated discounts first. |
| obligation to approved credits | 1 to many | `obligation_id`; aggregate authorized credits first. |
| obligation to invoices | 1 to zero/many | `obligation_id` plus `billing_period_start`; absence is retained. |
| invoice to invoice credits | 1 to many | `invoice_id`; aggregate credits before billing totals. |
| invoice to payment events | 1 to zero/many | `invoice_id`; aggregate distinct settled cash and linked refunds before reconciliation. |
| customer to product activity | 1 to many | `customer_id`; use separately for activity analysis. |
| source to checkpoints | 1 to many | `source_name`; choose the latest qualifying checkpoint through cutoff. |

### Index rationale

| Index | Supports |
| --- | --- |
| `event_deliveries_event_idx`, `event_deliveries_batch_idx` | Delivery deduplication/audit lookup by source event and batch inspection. |
| `source_checkpoints_latest_idx` | Latest completeness checkpoint by source. |
| `subscription_history_*_period_idx`, `plan_price_effective_idx`, `discounts_subscription_period_idx` | Effective-dated range joins by subscription/customer/plan and period. |
| `obligations_period_subscription_idx` | Period cohort scans and subscription-period matching. |
| `approved_credits_obligation_idx`, `invoices_obligation_period_idx` | Pre-aggregation of obligation credits and invoices. |
| `payment_settlement_once_idx`, `payment_events_invoice_occurred_idx`, `payment_events_related_idx` | Settlement deduplication, invoice cash aggregation, and refund/reversal linkage. |
| `product_activity_customer_occurred_idx` | Customer activity history analysis. |

### Money-inflating join example

Suppose one invoice is 10,000 paise and has two payment events, 4,000 and 6,000 paise. Joining invoice to both events and summing `invoice.total_paise` produces 20,000 paise. If there are also two invoice-credit rows, a direct invoice × credits × payments join yields four invoice rows and two copies per child. Aggregate invoice credits by `invoice_id` and settled/refunded events by invoice (with distinct settlement IDs) in separate subqueries first, then join those one-row-per-invoice aggregates to invoices. Compute each obligation's E, B, P, U, V, O, and X at that grain before summing.

## Migrate and verify in the isolated database

With dependencies installed and PostgreSQL available, the smoke command runs migrations against `billing_test` only, verifies the January-to-March month-end cadence, then runs the migration runner a second time. The second pass must report zero changes. The runner refuses to connect if `BILLING_TEST_DATABASE` is not exactly `billing_test` or equals `BILLING_DATABASE`.
