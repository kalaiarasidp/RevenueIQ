"""Build comparable snapshots in the isolated fixture database."""
import json
import sys
from pathlib import Path

from run_migrations import connect_database, migrate_once, verify_month_end

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from revenueiq.ingest import ingest
from revenueiq.refresh import build

FIXTURE = ROOT / "fixtures/reconciliation_cases/december_2025"
PROJECT = ROOT / "dbt"


def check_fixture(conn):
    answers = json.loads((FIXTURE / "expected_results.json").read_text())
    for snapshot in answers["snapshots"]:
        rows = conn.execute("""select obligation_id,expected_paise,billed_paise,net_cash_paise,
            underbilling_paise,overbilling_paise,outstanding_paise,excess_cash_paise,
            bridge_lhs_paise,bridge_rhs_paise,bridge_residual_paise,provisional
            from analytics.fct_obligation_reconciliation
            where cutoff_at=%s and known_at=%s order by obligation_id""",
            (snapshot["cutoff_at"],snapshot["knowledge_at"])).fetchall()
        keys = [*"EBPUVOX","identity_lhs","identity_rhs","identity_residual"]
        cases = snapshot["cases"]
        if [r[0] for r in rows] != sorted(cases):
            raise ValueError("Unexpected fixture obligations")
        for oid,*values,provisional in rows:
            if dict(zip(keys,values)) != cases[oid] or provisional != snapshot["provisional"]:
                raise ValueError((snapshot["name"],oid,values,provisional))
        totals = dict(zip(keys,map(sum,zip(*(r[1:-1] for r in rows)))))
        if totals != snapshot["totals"]:
            raise ValueError(totals)
        print(snapshot["name"], {k:int(v) for k,v in totals.items()})


def main():
    with connect_database() as conn:
        print("Migration passes",migrate_once(conn),migrate_once(conn))
        verify_month_end(conn)
        print(ingest(conn,FIXTURE,fixture=True)["status"])

        def saved_rows():
            if not conn.execute("select to_regclass('analytics.fct_obligation_reconciliation')").fetchone()[0]:
                return {}
            return dict(conn.execute("""select (cutoff_at,known_at,obligation_id)::text,to_jsonb(f)
                from analytics.fct_obligation_reconciliation f""").fetchall())

        before = saved_rows()
        for end, known in [(4,4),(4,7),(7,7)]:
            build(f"2025-12-{end:02}T00:00:00Z",f"2025-12-{known:02}T00:00:00Z",True)
            after = saved_rows()
            if any(after.get(key) != row for key,row in before.items()):
                raise ValueError("A prior snapshot changed")
            before = after
        check_fixture(conn)
        changes = conn.execute("""select population,phase,gap_before,gap_after,late_settlement,later_payment
            from analytics.what_changed where t0=%s and t1=%s order by population,phase desc""",
            ("2025-12-04T00:00:00Z","2025-12-07T00:00:00Z")).fetchall()
        for scope in ("original_population", "whole_book"):
            transitions = [row[1:] for row in changes if row[0] == scope]
            if transitions != [("revision",190000,90000,100000,0),("movement",90000,30000,0,60000)]:
                raise ValueError((scope,transitions))
            print(scope, "INR 1900 -> 900 -> 300 (1000 late, 600 later cash)")
        for name in ("what_changed", "change_explanations", "change_drillthrough", "audit_bde", "trace_a", "interview_reconciliation"):
            query = (PROJECT / "analyses" / (name + ".sql")).read_text()
            print(name, len(conn.execute(query).fetchall()), "rows")


if __name__ == "__main__":
    main()
