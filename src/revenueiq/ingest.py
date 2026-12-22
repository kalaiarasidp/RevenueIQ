"""Load observed CSVs atomically. Only named feeds can enter staging."""
import argparse
import csv
import hashlib
import io
import json
import os
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from revenueiq.generate import FIELDS

OPTIONAL = {"refund_id", "original_settlement_id", "provider_settlement_id", "invoice_id", "details"}
EVENTS = {"settled", "failed", "attempted", "authorized", "refunded", "reversed"}


def validate(row, source):
    if None in row or any(v is None or (not v.strip() and k not in OPTIONAL) for k, v in row.items()):
        return "missing_value"
    if source == "contract_terms" and row["event_type"] not in ("terms_published","cancelled"):
        return "invalid_contract_event"
    if source == "invoices" and row["event_type"] != "invoice_issued":
        return "invalid_invoice_event"
    if source == "invoices" and not row["invoice_id"]:
        return "missing_invoice_id"
    if row.get("currency", "INR") != "INR":
        return "invalid_currency"
    for key, value in row.items():
        if key.endswith("_paise") or key in ("units", "renewal_day"):
            if not value.isascii() or not value.isdigit() or len(value) > 19 or int(value) >= 2**63:
                return "invalid_amount"
            if key == "renewal_day" and not 1 <= int(value) <= 31:
                return "invalid_day"
        if key.endswith(("_at", "_watermark")):
            try:
                if datetime.fromisoformat(value).utcoffset() != timedelta(0):
                    return "utc_required"
            except ValueError:
                return "invalid_timestamp"
        if key in ("valid_from", "valid_to", "billing_period_start", "cohort_month", "week_start"):
            try:
                d = date.fromisoformat(value)
                if key in ("cohort_month", "billing_period_start") and d.day != 1:
                    return "invalid_period"
            except ValueError:
                return "invalid_date"
    if "valid_to" in row and row["valid_from"] >= row["valid_to"]:
        return "invalid_interval"
    if "occurred_at" in row and datetime.fromisoformat(row["received_at"]) < datetime.fromisoformat(row["occurred_at"]):
        return "received_before_occurred"
    if "approved" in row and row["approved"].lower() not in ("true", "false"):
        return "invalid_approval"
    if source == "source_checkpoints":
        if row["feed_status"] not in ("complete", "incomplete", "stale", "failed"):
            return "invalid_status"
        if max(row["event_watermark"], row["received_watermark"]) > row["checkpoint_at"]:
            return "invalid_watermark"
    if source in ("payment_events", "raw_deliveries"):
        kind = row["event_type"]
        if kind not in EVENTS:
            return "invalid_event_type"
        if bool(row["provider_settlement_id"]) != (kind == "settled"):
            return "invalid_settlement_id"
        if kind not in ('refunded','reversed') and row.get('original_settlement_id'):
            return 'unexpected_charge_link'
        if kind == "refunded" and not row.get("refund_id"):
            return "missing_refund_id"
        if kind in ("refunded", "reversed") and not row.get("original_settlement_id"):
            return "missing_charge_link"


def read_feed(data, source):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    fields = set(FIELDS[source].split())
    header = reader.fieldnames or []
    optional = {"refund_id", "original_settlement_id"}
    if source == "obligations":
        optional.add("price_paise")
    if len(set(header)) != len(header) or set(header) - fields or fields - set(header) - optional:
        raise ValueError(f"Unexpected or missing columns in {source}")
    for number, row in enumerate(reader, 2):
        reason = validate(row, source)
        if None in row:
            row["extra_values"] = row.pop(None)
        yield number, row, reason


def stage(conn, files):
    conn.execute("""create temporary table incoming (
        feed text, n int, r jsonb, reason text, primary key(feed,n)
    ) on commit drop""")
    pending = {}
    for source, path in files.items():
        data = path.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        if conn.execute("select 1 from meta.ingested_files where source_name=%s and file_sha256=%s",
                        (source, checksum)).fetchone():
            continue
        pending[source] = checksum
        with conn.cursor().copy("copy incoming from stdin") as bulk:
            for number, row, reason in read_feed(data, source):
                bulk.write_row((source, number, Jsonb(row), reason))
    conn.execute("analyze incoming")
    return pending


def load_dimensions(conn, batch, fixture):
    # The hand fixture has a single term and no separate CRM export.
    if fixture:
        conn.execute("""insert into billing.customers(customer_id,created_at)
            select distinct 'customer_'||(r->>'subscription_id'), (r->>'occurred_at')::timestamptz
            from incoming where feed='contract_terms' and reason is null on conflict do nothing""")
        conn.execute("""insert into billing.subscriptions
            select r->>'subscription_id','customer_'||(r->>'subscription_id'),
                   (r->>'occurred_at')::timestamptz,(r->>'occurred_at')::timestamptz
            from incoming where feed='contract_terms' and reason is null on conflict do nothing""")

    def apply(feed, query, key, reason="invalid_reference"):
        # Only returned source keys were accepted by the curated table.
        conn.execute(f"""with src as (
              select r, %s::uuid as batch from incoming where feed=%s and reason is null
            ), added as ({query} on conflict do nothing returning {key})
            update incoming set reason='accepted' where feed=%s and reason is null
            and r->>'{key}' in (select {key} from added)""", (batch, feed, feed))
        conn.execute("update incoming set reason=%s where feed=%s and reason is null", (reason, feed))

    apply("customers", """insert into billing.customers(customer_id,created_at)
        select r->>'customer_id',(r->>'created_at')::timestamptz from src""", "customer_id")
    apply("subscriptions", """insert into billing.subscriptions
        select r->>'subscription_id',customer_id,created_at,(r->>'anniversary_at')::timestamptz
        from src join billing.customers on customer_id=r->>'customer_id'""", "subscription_id")
    conn.execute("""update incoming i set reason='unknown_subscription'
        where i.feed='contract_terms' and i.reason is null and not exists (
        select from billing.subscriptions where subscription_id=i.r->>'subscription_id')""")
    conn.execute("""insert into billing.plans
        select distinct r->>'plan_id',r->>'plan_id' from incoming
        where feed='contract_terms' and reason is null on conflict do nothing""")
    # One price version per distinct catalogue term. Identical prices shared by
    # customers on different anniversaries use the same calendar month.
    conn.execute("""with prices as (
        select r->>'plan_id' plan, date_trunc('month',(r->>'valid_from')::date)::date m,
               (r->>'price_paise')::bigint amount, min((r->>'received_at')::timestamptz) seen,
               min(r->>'source_event_id') event,min((r->>'occurred_at')::timestamptz) happened
        from incoming where feed='contract_terms' and reason is null
        group by 1,2,3
    )
    insert into billing.plan_price_versions(plan_id,valid_during,price_paise,recorded_at,
        ingestion_batch_id,revision,source_event_id,occurred_at)
    select plan,daterange(m,(m+interval '1 month')::date),amount,seen,%s,
           (select coalesce(max(revision),0) from billing.plan_price_versions where plan_id=plan)
           + row_number() over(partition by plan order by m,amount),event,happened
    from prices where not exists (select from billing.plan_price_versions
        where plan_id=plan and lower(valid_during)=m and price_paise=amount)""",(batch,))
    apply("contract_terms", """insert into billing.subscription_history
        (subscription_id,customer_id,plan_id,status,valid_during,recorded_at,ingestion_batch_id,revision,source_event_id,occurred_at)
        select s.subscription_id,s.customer_id,r->>'plan_id',
          case when r->>'event_type'='cancelled' then 'cancelled' else 'active' end,
          daterange((r->>'valid_from')::date,case when r->>'event_type'<>'cancelled' then (r->>'valid_to')::date end),
          (r->>'received_at')::timestamptz,batch,
          (select coalesce(max(revision),0) from billing.subscription_history h where h.subscription_id=s.subscription_id)
          + row_number() over(partition by s.subscription_id order by r->>'valid_from', r->>'source_event_id'),
          r->>'source_event_id',(r->>'occurred_at')::timestamptz from src join billing.subscriptions s on s.subscription_id=r->>'subscription_id'""",
          "source_event_id")
    conn.execute("""insert into billing.billing_periods
        select distinct (r->>'billing_period_start')::date,
        ((r->>'billing_period_start')::date+interval '1 month')::date
        from incoming where feed='obligations' and reason is null on conflict do nothing""")
    apply("obligations", """insert into billing.obligations
        select r->>'obligation_id',h.subscription_id,(r->>'billing_period_start')::date,
            h.plan_id,p.plan_price_version_id,p.price_paise,'INR',(r->>'due_at')::timestamptz,
            (r->>'received_at')::timestamptz,batch,(r->>'occurred_at')::timestamptz
        from src join billing.subscription_history h on h.subscription_id=r->>'subscription_id'
             and h.valid_during @> (r->>'due_at')::date and h.status='active'
        join billing.plan_price_versions p on p.plan_id=h.plan_id and p.valid_during @> (r->>'due_at')::date
        order by h.revision desc,p.revision desc""", "obligation_id")
    apply("discounts", """insert into billing.discounts
        (discount_id,subscription_id,valid_during,amount_paise,approved,recorded_at,ingestion_batch_id,revision,source_event_id,occurred_at)
        select r->>'discount_id',subscription_id,daterange((r->>'valid_from')::date,(r->>'valid_to')::date),
        (r->>'amount_paise')::bigint,(r->>'approved')::boolean,(r->>'received_at')::timestamptz,batch,1,
        r->>'source_event_id',(r->>'occurred_at')::timestamptz from src join billing.subscriptions on subscription_id=r->>'subscription_id'""","discount_id")
    apply("approved_credits", """insert into billing.approved_credits
        select r->>'credit_id',obligation_id,(r->>'amount_paise')::bigint,r->>'approval_reference',
        (r->>'approved_at')::timestamptz,(r->>'recorded_at')::timestamptz,batch,1,null
        from src join billing.obligations on obligation_id=r->>'obligation_id'""","credit_id")
    apply("invoices", """insert into billing.invoices
        select r->>'invoice_id',obligation_id,billing_period_start,(r->>'occurred_at')::timestamptz,
        due_at,(r->>'total_paise')::bigint,'INR',r->>'source_event_id',r->>'event_type',
        (r->>'occurred_at')::timestamptz,(r->>'received_at')::timestamptz,batch
        from src join billing.obligations on obligation_id=r->>'obligation_id'
        and billing_period_start=(r->>'billing_period_start')::date""","invoice_id")
    conn.execute("""insert into billing.invoice_lines
        select invoice_id,invoice_id,total_paise,occurred_at,received_at,ingestion_batch_id
        from billing.invoices where ingestion_batch_id=%s""",(batch,))
    conn.execute("""update incoming set r=r||jsonb_build_object('source_event_id',
        (r->>'obligation_id')||'/'||(r->>'week_start')) where feed='usage' and reason is null""")
    apply("usage", """insert into billing.product_activity
        (customer_id,subscription_id,source_name,source_event_id,event_type,occurred_at,received_at,ingestion_batch_id,activity)
        select customer_id,subscription_id,'usage',r->>'source_event_id','weekly_usage',
        (r->>'week_start')::timestamptz,(r->>'week_start')::timestamptz,batch,r
        from src join billing.obligations o on o.obligation_id=r->>'obligation_id'
        join billing.subscriptions using(subscription_id)""","source_event_id")
    conn.execute("""insert into meta.source_checkpoints
        (source_name,ingestion_batch_id,checkpoint_at,event_watermark,received_watermark,feed_status,details,received_at)
        select r->>'source_name',%s,(r->>'checkpoint_at')::timestamptz,(r->>'event_watermark')::timestamptz,
        (r->>'received_watermark')::timestamptz,r->>'feed_status',r->>'details',(r->>'received_at')::timestamptz
        from incoming where feed='source_checkpoints' and reason is null""",(batch,))


def classify_rows(conn):
    # Compare the immutable part only. A new arrival can carry an old event.
    conn.execute("""alter table incoming add column k text, add column body jsonb""")
    conn.execute("""update incoming set k=case feed
        when 'payment_events' then jsonb_build_array(r->>'provider_name',r->>'source_event_id')::text
        when 'raw_deliveries' then jsonb_build_array(r->>'provider_name',r->>'raw_delivery_id')::text
        when 'source_checkpoints' then jsonb_build_array(r->>'source_name',r->>'checkpoint_at')::text
        when 'usage' then jsonb_build_array(r->>'obligation_id',r->>'week_start')::text
        when 'customers' then r->>'customer_id'
        when 'subscriptions' then r->>'subscription_id'
        when 'approved_credits' then r->>'credit_id'
        else r->>'source_event_id' end,
        body=case when feed='payment_events' then r-'received_at'-'ingestion_batch_id'
                  else r-'ingestion_batch_id' end where reason is null""")
    conn.execute("""with ranked as (
        select i.feed,i.n,case
          when o.payload is not null and o.payload<>i.body then 'immutable_conflict'
          when o.payload=i.body then 'replay'
          when min(body::text) over w <> max(body::text) over w then 'immutable_conflict'
          when row_number() over(partition by i.feed,i.k order by i.r->>'received_at',n)>1 then 'replay'
          end as issue
        from incoming i left join meta.observed_records o on o.feed=i.feed and o.record_key=i.k
        where i.reason is null window w as (partition by i.feed,i.k)
    ) update incoming i set reason=issue from ranked a where i.feed=a.feed and i.n=a.n
      and a.issue is not null""")


def payments(conn, batch):
    # Two exports of the same transactions. Pool them before choosing the first receipt.
    conn.execute("""create temporary table pay on commit drop as
        select feed,n,r->>'provider_name' provider,r->>'source_event_id' eid,
        nullif(r->>'invoice_id','') invoice, nullif(r->>'provider_settlement_id','') sid,
        r->>'event_type' kind,(r->>'amount_paise')::bigint amount,
        (r->>'occurred_at')::timestamptz happened,(r->>'received_at')::timestamptz arrived,
        nullif(r->>'refund_id','') refund, nullif(r->>'original_settlement_id','') original
        from incoming where feed in ('payment_events','raw_deliveries') and reason is null""")
    conn.execute("""with compared as (
        select p.*,e.payment_event_id prior, s.payment_event_id settled,
          case
            when e.payment_event_id is not null and
              (e.invoice_id,e.event_type,e.amount_paise,e.occurred_at,e.provider_settlement_id,e.refund_id,parent.provider_settlement_id)
              is distinct from (invoice,kind,amount,happened,sid,refund,original) then 'immutable_conflict'
            when e.payment_event_id is not null then 'replay'
            when min(row(invoice,kind,amount,happened,sid,refund,original)::text) over w <>
                 max(row(invoice,kind,amount,happened,sid,refund,original)::text) over w then 'immutable_conflict'
            when invoice is not null and i.invoice_id is null then 'unknown_invoice'
            when sid is not null and (s.payment_event_id is not null or
              min(eid) over(partition by provider,sid)<>max(eid) over(partition by provider,sid))
              then 'settlement_collision'
            when row_number() over(partition by provider,eid order by arrived,feed desc,n)>1 then 'replay'
          end issue
        from pay p left join billing.payment_events e on e.provider_name=provider and e.source_event_id=eid
        left join billing.payment_events parent on parent.payment_event_id=e.related_payment_event_id
        left join billing.payment_events s on s.provider_name=provider and s.provider_settlement_id=sid
        left join billing.invoices i on i.invoice_id=invoice
        window w as (partition by provider,eid)
    ) update incoming i set reason=c.issue from compared c where i.feed=c.feed and i.n=c.n""")
    for linked in (False, True):
        conn.execute("""insert into billing.payment_events
            (provider_name,source_event_id,provider_settlement_id,invoice_id,event_type,
             amount_paise,related_payment_event_id,occurred_at,received_at,ingestion_batch_id,refund_id)
            select provider,eid,sid,invoice,kind,amount,c.payment_event_id,happened,arrived,%s,refund
            from pay p join incoming i using(feed,n)
            left join billing.payment_events c on c.provider_name=provider and c.provider_settlement_id=original
            where i.reason is null and (original is not null)=%s
              and (original is null or c.payment_event_id is not null)""",(batch,linked))
    conn.execute("""update incoming i set reason='missing_charge_link'
        from pay p where i.feed=p.feed and i.n=p.n and p.original is not null
        and not exists(select from billing.payment_events where provider_name=p.provider and source_event_id=p.eid)""")
    # The optional business export mirrors the first raw delivery. Count only
    # additional transport deliveries as redeliveries.
    conn.execute("""update incoming i set reason='accepted'
        from pay p where i.feed='payment_events' and i.n=p.n and p.feed=i.feed
        and i.reason='replay' and exists (
            select from pay q where q.feed='raw_deliveries' and q.provider=p.provider
              and q.eid=p.eid and q.arrived=p.arrived)""")
    conn.execute("""insert into raw.event_deliveries
        (source_name,raw_delivery_id,source_event_id,event_type,occurred_at,received_at,
         ingestion_batch_id,payload,parse_status,parse_error)
        select provider,r->>'raw_delivery_id',eid,kind,happened,arrived,%s,r,
        case when reason is null or reason='replay' then 'parsed' else 'malformed' end,
        nullif(reason,'replay') from pay join incoming using(feed,n) where feed='raw_deliveries'
        on conflict do nothing""",(batch,))


def ingest(conn, directory, fixture=False, fail=False):
    start = time.perf_counter()
    directory = directory.resolve()
    if any(p.lower() == "evaluation_only" for p in directory.parts):
        raise ValueError("Evaluation input forbidden")
    files = {}
    for feed in FIELDS:
        path = directory / (feed + ".csv")
        if path.is_file():
            if path.resolve().parent != directory or path.is_symlink():
                raise ValueError("Unexpected input link")
            files[feed] = path
    if not files:
        raise ValueError("No observed feeds")
    batch = uuid.uuid4()
    with conn.transaction():
        actual = conn.execute("select current_database()").fetchone()[0]
        if actual != ("billing_test" if fixture else "billing_dev"):
            raise ValueError("Incorrect database")
        conn.execute("set local role revenueiq_ingest")
        if conn.execute("""select rolsuper or pg_has_role(current_user,'pg_read_server_files','member')
                             from pg_roles where rolname=current_user""").fetchone()[0]:
            raise RuntimeError("Unsafe ingestion role")
        conn.execute("set local timezone='UTC'")
        conn.execute("select pg_advisory_xact_lock(741923062)")
        pending = stage(conn, files)
        if not pending:
            conn.execute("drop table pg_temp.incoming")
            return {"status":"already_loaded","new_records":0}
        conn.execute("insert into meta.ingestion_batches values(%s,'observed',now(),null,'running')",(batch,))
        classify_rows(conn)
        load_dimensions(conn,batch,fixture and "subscriptions" not in files)
        payments(conn,batch)
        conn.execute("""insert into meta.observed_records
            select feed,k,body,%s from incoming where reason is null or reason='accepted'
            or (feed='raw_deliveries' and reason='replay') on conflict do nothing""",(batch,))
        conn.execute("""insert into meta.ingestion_rejects
            (ingestion_batch_id,source_name,file_name,row_number,reason_code,raw_record)
            select %s,feed,feed||'.csv',n,reason,r from incoming
            where reason not in ('accepted','replay')""",(batch,))
        if fail:
            raise RuntimeError("Simulated interruption")
        counts = Counter()
        for feed, checksum in pending.items():
            record = conn.execute("""insert into meta.ingested_files
                select %s,%s,%s,%s,count(*),count(*) filter(where reason is null or reason='accepted'),
                count(*) filter(where reason='replay'),count(*) filter(where reason not in ('accepted','replay')),
                %s,clock_timestamp() from incoming where feed=%s
                returning row_count,new_records,redeliveries,rejects""",
                (feed,checksum,files[feed].name,batch,int((time.perf_counter()-start)*1000),feed)).fetchone()
            counts.update(dict(zip(("rows","new_records","redeliveries","rejects"),record)))
        conn.execute("drop table pg_temp.pay,pg_temp.incoming")
        status = "partial" if counts["rejects"] else "complete"
        conn.execute("update meta.ingestion_batches set completed_at=clock_timestamp(),status=%s where ingestion_batch_id=%s",
                     (status,batch))
    return dict(counts,status=status,batch=str(batch),elapsed_ms=int((time.perf_counter()-start)*1000),sha256=pending)


def main():
    from revenueiq.refresh import build, held_cutoffs

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path)
    parser.add_argument("--fixture",action="store_true")
    args = parser.parse_args()
    database = os.environ["BILLING_TEST_DATABASE" if args.fixture else "BILLING_DATABASE"]
    if os.environ["BILLING_DATABASE"].lower() == os.environ["BILLING_TEST_DATABASE"].lower():
        raise ValueError("Development and fixture targets must differ")
    with psycopg.connect(host=os.environ["BILLING_HOST"],port=os.environ["BILLING_PORT"],
                         user=os.environ["BILLING_USER"],password=os.environ["BILLING_PASSWORD"],
                         dbname=database,autocommit=True) as conn:
        print(json.dumps(ingest(conn,args.directory,args.fixture),sort_keys=True))
        # Refresh after commit. A replay also retries a failed downstream build.
        for cutoff, known in held_cutoffs(conn):
            build(cutoff,known,args.fixture)


if __name__ == "__main__":
    main()
