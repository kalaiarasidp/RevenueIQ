"""Refresh held cutoffs after an observed load has committed."""
import json
import os
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2] / "dbt"


def build(cutoff, known, fixture):
    from dbt.cli.main import dbtRunner

    for key in ("HOST","PORT","USER","PASSWORD"):
        os.environ["DBT_"+key] = os.environ["BILLING_"+key]
    os.environ.update(DBT_DATABASE="billing_test" if fixture else "billing_dev",
                      DBT_SEND_ANONYMOUS_USAGE_STATS="false")
    params = dict(cutoff=cutoff, known_at=known, fixture=fixture,
                  grace_hours=int(os.getenv("BILLING_GRACE_HOURS","48")))
    with tempfile.TemporaryDirectory(dir=PROJECT) as folder:
        (Path(folder) / "profiles.yml").write_bytes((PROJECT / "profiles.yml.example").read_bytes())
        result = dbtRunner().invoke(["build","--project-dir",str(PROJECT),"--profiles-dir",folder,
                                     "--vars",json.dumps(params),"--no-version-check","--quiet"])
        if not result.success:
            raise RuntimeError(result.exception or "dbt build failed")


def held_cutoffs(conn):
    if not conn.execute("select to_regclass('analytics.issue_review_history')").fetchone()[0]:
        return []
    return conn.execute("""
        with latest as (
            select distinct on (cutoff_at,obligation_id,issue_code)
                   cutoff_at,known_at,review_status
            from analytics.issue_review_history
            order by cutoff_at,obligation_id,issue_code,known_at desc
        ), arrivals as (
            select max(t) as observed from (
              select max(coalesce(received_at,checkpoint_at)) t from meta.source_checkpoints
              union all select max(received_at) from billing.payment_events
              union all select max(received_at) from billing.invoices
              union all select max(received_at) from billing.invoice_credits
              union all select max(recorded_at) from billing.approved_credits
              union all select max(recorded_at) from billing.discounts
              union all select max(recorded_at) from billing.subscription_history
              union all select max(recorded_at) from billing.plan_price_versions
              union all select max(recorded_at) from billing.obligations
            ) times
        )
        select distinct to_char(cutoff_at at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"'),
               to_char(observed at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"')
        from latest cross join arrivals
        where review_status='HOLD' and observed>known_at
    """).fetchall()
