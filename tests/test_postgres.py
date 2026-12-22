"""Run against a migrated billing_test. All test changes roll back."""
import csv
import os
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.getenv("REVENUEIQ_INTEGRATION") != "1", reason="requires billing_test")
ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures/reconciliation_cases/december_2025"


@pytest.fixture
def db():
    from run_migrations import connect_database
    from revenueiq.ingest import ingest
    with connect_database() as conn, conn.transaction(force_rollback=True):
        result = ingest(conn, FIX, True)
        assert result["status"] in ("complete","already_loaded")
        yield conn


def read(name):
    with (FIX / name).open() as stream:
        return list(csv.DictReader(stream))


def load(db, data, fail=False):
    from revenueiq.ingest import ingest
    folder = ROOT / ".test-temp" / str(uuid.uuid4())
    folder.mkdir(parents=True)
    with (folder / "raw_deliveries.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)
    return ingest(db,folder,True,fail)


def settled(db):
    return db.execute("select sum(amount_paise) from billing.payment_events where event_type='settled'").fetchone()[0]


def test_replay_and_shuffled_deliveries(db):
    from revenueiq.ingest import ingest
    assert settled(db) == 330000
    assert ingest(db,FIX,True)["status"] == "already_loaded"
    shuffled = list(reversed(read("raw_deliveries.csv")))
    assert load(db,shuffled)["new_records"] == 0
    assert settled(db) == 330000
    assert db.execute("select count(*) from raw.event_deliveries").fetchone()[0] == 10


def test_late_batch_and_failure(db):
    row = dict(read("raw_deliveries.csv")[2],raw_delivery_id="later",received_at="2025-12-09T00:00:00Z")
    assert load(db,[row])["redeliveries"] == 1
    assert settled(db) == 330000
    assert db.execute("select count(*) from raw.event_deliveries").fetchone()[0] == 11
    fresh = dict(row,source_event_id="new",provider_settlement_id="new",raw_delivery_id="fresh")
    with pytest.raises(RuntimeError,match="Simulated"):
        load(db,[fresh],True)
    assert settled(db) == 330000
    assert load(db,[fresh])["new_records"] == 1
    assert load(db,[fresh])["status"] == "already_loaded"
    assert settled(db) == 430000


def test_rejects_and_conflicting_first_delivery(db):
    base = read("raw_deliveries.csv")[2]
    bad = dict(base,source_event_id="bad",raw_delivery_id="bad",provider_settlement_id="bad")
    changes = [dict(bad,raw_delivery_id="conflict",amount_paise="10"),bad,
               dict(base,raw_delivery_id="different",amount_paise="5"),
               dict(bad,source_event_id="wrong",raw_delivery_id="wrong",invoice_id="unknown"),
               dict(base,amount_paise="-1"),dict(base,received_at="not-a-date")]
    result = load(db,changes)
    assert result["rejects"] == 6
    codes = db.execute("select reason_code from meta.ingestion_rejects where ingestion_batch_id=%s",(result["batch"],)).fetchall()
    assert sorted(x[0] for x in codes) == ["immutable_conflict"]*3+["invalid_amount","invalid_timestamp","unknown_invoice"]
    assert settled(db) == 330000


def render(db, name, cutoff="2025-12-07T00:00:00Z", hours=48):
    # Execute the model SQL with transaction-local inputs. dbt build separately
    # checks the actual macros, dependencies and incremental materializations.
    import jinja2
    project = ROOT / "dbt"
    models = project / "models"
    path = next(models.rglob(name+".sql"))
    env = jinja2.Environment(extensions=["jinja2.ext.do"])
    macros = (project / "macros/snapshot_parameters.sql").read_text()
    sql = env.from_string(macros+path.read_text()).render(
        **{"return":lambda value:value},config=lambda **kw:"",source=lambda schema,table:schema+"."+table,
        ref=lambda model:"pg_temp."+model, is_incremental=lambda:False,
        var=lambda key,default=None:{"cutoff":cutoff,"grace_hours":hours,"known_at":"2025-12-07T00:00:00Z","fixture":True}.get(key,default),
        modules={"re":__import__("re"),"datetime":__import__("datetime")})
    db.execute("create temporary table "+name+" as "+sql)


def test_anniversaries_prices_cancellations_and_waiver(db):
    db.execute("""
        insert into billing.subscriptions
        select x,'customer_subscription_A','2025-01-31Z','2025-01-31Z'
        from unnest(array['before','after','switch','free','ambiguous','missing']) x;
        insert into billing.plans values ('free','zero'),('ambiguous','tie'),('missing','no price');
        insert into billing.plan_price_versions(plan_id,price_paise,valid_during,recorded_at,ingestion_batch_id,revision)
        select x,v,'[2025-01-01,2025-12-01)','2025-01-01Z',b,n from
          (values ('free',0,1),('ambiguous',100,1),('ambiguous',200,2)) a(x,v,n)
          cross join (select ingestion_batch_id b from meta.ingestion_batches limit 1) batch;
        insert into billing.subscription_history(subscription_id,customer_id,plan_id,status,valid_during,recorded_at,ingestion_batch_id,revision)
        select x,'customer_subscription_A',plan,case when x in ('before','after') and n=2 then 'cancelled' else 'active' end,span::daterange,'2025-01-01Z',b,n from
        (values ('before','free','[2025-01-31,2025-02-27)',1),
                ('after','free','[2025-01-31,2025-03-01)',1),
                ('before','free','[2025-02-27,)',2),
                ('after','free','[2025-03-01,)',2),
                ('switch','free','[2025-01-31,2025-03-31)',1),
                ('switch','ambiguous','[2025-03-31,2025-04-01)',2),
                ('free','free','[2025-01-31,2025-02-01)',1),
                ('ambiguous','ambiguous','[2025-01-31,2025-02-01)',1),
                ('missing','missing','[2025-01-31,2025-02-01)',1)) t(x,plan,span,n)
        cross join (select ingestion_batch_id b from meta.ingestion_batches limit 1) batch
    """)
    render(db,"stg_invoices")
    render(db,"int_obligation_schedule")
    rows = db.execute("""select subscription_id,renewal::text,plan_id,expected_paise,exception_reason
        from int_obligation_schedule""").fetchall()
    data = {(s,d):(p,e,r) for s,d,p,e,r in rows}
    assert len(data)==len(rows)
    assert ("before","2025-02-28") not in data
    assert data["after","2025-02-28"][1]==0
    assert data["switch","2025-02-28"][0]=="free"
    assert data["switch","2025-03-31"][0]=="ambiguous"
    assert data["free","2025-01-31"][1]==0
    assert data["ambiguous","2025-01-31"][1:]==(None,"overlapping_prices")
    assert data["missing","2025-01-31"][1:]==(None,"missing_price")
    assert data["subscription_B","2025-12-01"][1]==80000
    assert data["subscription_E","2025-12-01"][1]==40000
    assert data["subscription_D","2025-12-01"][2]=="missing_invoice"


def test_multiple_lines_refunds_cash_control_and_failed_attempts(db):
    db.execute("""
        insert into billing.invoice_lines
        select 'extra'||n,invoice_id,1000,occurred_at,received_at,ingestion_batch_id
        from billing.invoices cross join generate_series(1,2) n where invoice_id='invoice_A';
        insert into billing.invoice_credits
        select 'memo',invoice_id,2000,'memo','credited',occurred_at,received_at,ingestion_batch_id
        from billing.invoices where invoice_id='invoice_A';
        insert into billing.approved_credits
        select 'credit','obligation_A',500,'ref',occurred_at,received_at,ingestion_batch_id,1,null
        from billing.invoices where invoice_id='invoice_A';
        insert into billing.payment_events(provider_name,source_event_id,event_type,amount_paise,
          related_payment_event_id,occurred_at,received_at,ingestion_batch_id,refund_id)
        select provider_name,'r'||n,'refunded',1000,payment_event_id,occurred_at,received_at,
               ingestion_batch_id,case when n<3 then 'first' else 'second' end
        from billing.payment_events cross join generate_series(1,3) n where source_event_id='event_A_settled';
        insert into billing.payment_events(provider_name,source_event_id,event_type,amount_paise,
          provider_settlement_id,occurred_at,received_at,ingestion_batch_id)
        select provider_name,'orphan','settled',200,'orphan',occurred_at,received_at,ingestion_batch_id
        from billing.payment_events where source_event_id='event_A_settled'
    """)
    for name in ("stg_invoices","int_obligation_schedule","int_snapshot_feeds","int_feed_status","int_cash_ledger",
                 "fct_obligation_reconciliation","obligation_coverage"):
        render(db,name)
    assert db.execute("""select expected_paise,billed_paise,net_cash_paise,failed_attempts,line_count
        from fct_obligation_reconciliation where obligation_id='obligation_A'""").fetchone()==(99500,100000,98000,2,3)
    assert db.execute("select excluded_inr,control_residual_paise from obligation_coverage").fetchone()==(2,0)

def test_fresh_generated_feeds_and_role(db):
    from revenueiq.generate import generate
    from revenueiq.ingest import ingest
    folder = ROOT / ".test-temp" / str(uuid.uuid4())
    report = generate(42,"2025-01",10,50,"faulted",folder)
    result = ingest(db,folder,True)
    assert result["rejects"] == 0
    assert result["redeliveries"] == report["scenario_counts"]["repeated_delivery"]
    assert db.execute("""select count(*) from billing.obligations
                       where ingestion_batch_id=%s and occurred_at is not null""",
                      (result["batch"],)).fetchone()[0] == report["row_counts"]["obligations.csv"]
    assert db.execute("select current_user").fetchone()[0] == "revenueiq_ingest"
    assert not db.execute("select pg_has_role(current_user,'pg_read_server_files','member')").fetchone()[0]
    with pytest.raises(ValueError, match="Evaluation"):
        ingest(db,folder.parent / "evaluation_only",True)


def test_visibility_and_disputed_cash(db):
    db.execute("""
        insert into billing.plan_price_versions(plan_id,price_paise,valid_during,recorded_at,ingestion_batch_id,
            revision,supersedes_version_id,occurred_at)
        select plan_id,99000,valid_during,'2025-12-09Z',ingestion_batch_id,2,plan_price_version_id,'2025-12-02Z'
        from billing.plan_price_versions where plan_id='plan_A';
        insert into billing.payment_events(provider_name,source_event_id,provider_settlement_id,invoice_id,
            event_type,amount_paise,occurred_at,received_at,ingestion_batch_id,disputed)
        select provider_name,'dispute','other',invoice_id,'settled',999,occurred_at,received_at,ingestion_batch_id,true
        from billing.payment_events where source_event_id='event_A_settled'
    """)
    for name in ("stg_invoices","int_obligation_schedule","int_snapshot_feeds","int_feed_status","int_cash_ledger",
                 "fct_obligation_reconciliation","obligation_coverage"):
        render(db,name)
    assert db.execute("""select expected_paise,net_cash_paise,primary_reason
        from fct_obligation_reconciliation where obligation_id='obligation_A'""").fetchone()==(100000,100000,"cash_exception")
    assert db.execute("select control_residual_paise from obligation_coverage").fetchone()[0]==0

def test_conflicting_discounts_and_overlapping_terms(db):
    db.execute("""
        insert into billing.discounts(discount_id,subscription_id,valid_during,amount_paise,
            approved,recorded_at,ingestion_batch_id,revision)
        select 'second',subscription_id,valid_during,amount_paise,true,recorded_at,ingestion_batch_id,1
        from billing.discounts where subscription_id='subscription_E';
        insert into billing.subscription_history(subscription_id,customer_id,plan_id,status,valid_during,
            recorded_at,ingestion_batch_id,revision)
        select subscription_id,customer_id,plan_id,status,valid_during,recorded_at,ingestion_batch_id,2
        from billing.subscription_history where subscription_id='subscription_B'
    """)
    render(db,"stg_invoices")
    render(db,"int_obligation_schedule")
    assert db.execute("""select obligation_id,exception_reason from int_obligation_schedule
        where expected_paise is null order by 1""").fetchall()==[
        ("obligation_B","overlapping_terms"),("obligation_E","conflicting_discounts")]

@pytest.mark.parametrize("cutoff,hours,expected",[
    ("2025-12-02T23:59:00Z",48,"within_grace"),
    ("2025-12-03T00:00:00Z",48,"collection_risk"),
    ("2025-12-03T00:01:00Z",48,"collection_risk"),
    ("2025-12-03T00:00:00Z",72,"within_grace"),
    ("2025-12-02T00:00:00Z",24,"collection_risk"),
])
def test_outstanding_at_grace_boundary(db, cutoff, hours, expected):
    for name in ("stg_invoices","int_obligation_schedule","int_snapshot_feeds","int_feed_status",
                 "int_cash_ledger","fct_obligation_reconciliation"):
        render(db,name,cutoff,hours)
    assert db.execute("""select primary_reason from fct_obligation_reconciliation
                         where obligation_id='obligation_C'""").fetchone()[0]==expected
    # E settles at 13:00 on December 2, after the 24-hour boundary.
    assert not db.execute("""select 1 from fct_obligation_reconciliation
        where outstanding_paise=0 and primary_reason='collection_risk'""").fetchall()

def change_inputs(db):
    # Three retained snapshots. The dates do not depend on the December fixture.
    db.execute("""
        create temp table int_snapshot_feeds as
        select * from (values
            ('2026-01-04Z'::timestamptz,'2026-01-04Z'::timestamptz,true),
            ('2026-01-04Z','2026-01-07Z',true),
            ('2026-01-07Z','2026-01-07Z',true)
        ) v(cutoff_at,known_at,complete);
        create temp table fct_obligation_reconciliation as
        select cutoff_at,known_at,'existing'::text obligation_id,'subscription_1'::text subscription_id,
               10000 expected_paise,10000 net_cash_paise,10000 agreed_price_paise,
               1 plan_price_version_id,'term_1'::text contract_event_id,null::text discount_id,
               null::text credit_ids,0 discount_paise,0 approved_credit_paise,
               date '2026-01-01' renewal,timestamp '2026-01-01' anchor,'test'::text run_id,
               'invoice_event'::text invoice_source_event_ids,10000 billed_paise
        from int_snapshot_feeds;
        create temp table int_cash_ledger as
        select cutoff_at,known_at,'existing'::text obligation_id,'provider'::text provider_name,
               'settled'::text event_type,'settlement_1'::text transaction_id,
               'settlement_1'::text provider_settlement_id,'event_1'::text source_event_id,
               '2026-01-01Z'::timestamptz occurred_at,'2026-01-02Z'::timestamptz received_at,
               10000 source_cash_paise,1 seq,1 payment_event_id,null::int charge_id,
               null::text exclusion_reason
        from int_snapshot_feeds
    """)


def render_changes(db):
    for model in ("int_change_windows", "int_change_population", "int_change_cash",
                  "obligation_changes", "what_changed"):
        render(db,model)


def test_new_subscription_and_partial_refund(db):
    change_inputs(db)
    db.execute("""
        insert into fct_obligation_reconciliation
        select cutoff_at,known_at,'new','subscription_2',8000,0,8000,2,'term_2',null,null,
               0,0,'2026-01-06','2026-01-06','test','invoice_new',8000
        from int_snapshot_feeds where cutoff_at='2026-01-07Z';
        insert into int_cash_ledger
        select cutoff_at,known_at,'existing','provider','refunded','refund_1',null,'event_2',
               '2026-01-05Z','2026-01-06Z',-2500,1,2,1,null
        from int_snapshot_feeds where cutoff_at='2026-01-07Z';
        update pg_temp.fct_obligation_reconciliation set net_cash_paise=7500
        where obligation_id='existing' and cutoff_at='2026-01-07Z'
    """)
    render_changes(db)
    assert db.execute("""select population,entered,new_accrual,refund,gap_reduction,
                         unexplained_e,unexplained_p from what_changed
                         where phase='movement' order by population""").fetchall()==[
        ("original_population",0,0,-2500,-2500,0,0),
        ("whole_book",1,-8000,-2500,-10500,0,0)]
    assert db.execute("""select settlement_id,included_s0,included_s1,included_s2
                         from int_change_cash where event_type='refunded'""").fetchone()==(
        "settlement_1",False,False,True)


def test_corrected_term_exit_and_residual(db):
    change_inputs(db)
    db.execute("""
        update pg_temp.fct_obligation_reconciliation
           set agreed_price_paise=9000,expected_paise=9000,plan_price_version_id=2
         where known_at='2026-01-07Z';
        insert into fct_obligation_reconciliation
        select cutoff_at,known_at,'exited','subscription_2',6000,0,6000,3,'term_3',null,null,
               0,0,'2026-01-01','2026-01-01','test','invoice_old',6000
        from int_snapshot_feeds where cutoff_at='2026-01-04Z';
        update pg_temp.fct_obligation_reconciliation set net_cash_paise=10100
        where cutoff_at='2026-01-07Z'
    """)
    render_changes(db)
    assert db.execute("""select phase,corrected_term,exited_contract,unexplained_p,gap_reduction
                         from what_changed where population='original_population'
                         order by phase desc""").fetchall()==[
        ("revision",1000,0,0,1000),("movement",0,6000,100,6100)]
    assert db.execute("""select explanation_status from obligation_changes
                         where phase='movement' and obligation_id='existing'""").fetchone()==("unexplained",)


def test_unchanged_window(db):
    change_inputs(db)
    render_changes(db)
    assert db.execute("""select count(*) from what_changed
                         where gap_reduction=0 and delta_e=0 and delta_p=0 and unexplained_rows=0
                         and late_settlement=0 and later_payment=0 and refund=0""").fetchone()==(4,)

def test_unknown_price_is_not_zero_change(db):
    change_inputs(db)
    db.execute("""update pg_temp.fct_obligation_reconciliation
                  set expected_paise=null where known_at='2026-01-04Z'""")
    render_changes(db)
    assert db.execute("""select unknown_contracts,gap_before,gap_reduction from what_changed
                         where phase='revision' and population='whole_book'""").fetchone()==(1,None,None)
