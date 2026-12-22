# Subscription Billing Reconciliation and Payment Recovery Analysis

## Scope

This local portfolio project uses synthetic INR data to help a billing analyst explain differences between contracted charges and collected cash, prioritize reviews, and distinguish money received from amounts merely invoiced or attempted. The v1 analysis uses one billable subscription per monthly billing period (`obligation_id`), one plan per subscription per period, one currency, and no proration, tax, or foreign exchange. Scheduled obligations remain in scope when invoice issuance fails. Plan changes take effect on renewal. Invoices and payment attempts are separate records; price terms are versioned by effective date.

The project is intended for Python, PostgreSQL, SQL, dbt Core, Power BI Desktop, and Streamlit on a Windows laptop. PostgreSQL is the only service expected to run in Docker by default. Data is synthetic; the project does not use paid services or perform live payment actions. Metric definitions and review policy are in [docs/metrics.md](docs/metrics.md).

## Local setup in Windows PowerShell

Use Python 3.14 and Git. Run from the repository root. The Python environment uses [constraints.txt](constraints.txt). Edit the ignored `.env` before starting PostgreSQL and use matching local passwords for the server and client.

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\quickstart.ps1 setup
notepad.exe .env
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\quickstart.ps1 start
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\quickstart.ps1 check
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\quickstart.ps1 smoke
```

The Docker option publishes only PostgreSQL on loopback. A new volume initializes `billing_dev` and `billing_test`. Stop it with `docker compose stop postgres` to keep the volume. For native PostgreSQL skip start and stop. Configure the BILLING variables for your local server. Only if absent, create the two databases with `createdb -U billing_local billing_dev` and `createdb -U billing_local billing_test`. The local migration account needs schema, role and btree_gist creation privileges. On native installations add `-Database native` to the script calls. Smoke verifies the actual test database, applies migrations twice, checks renewals and runs pytest with transaction rollback for integration cases.

## Build and verify all three December snapshots

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\quickstart.ps1 snapshots
```

This command migrates the dedicated fixture database, ingests the [six cases](fixtures/reconciliation_cases/december_2025/README.md), runs dbt and verifies every obligation and total against the manual answers. It checks prior snapshots for changes and runs the [interview query](dbt/analyses/interview_reconciliation.sql), [A trace](dbt/analyses/trace_a.sql) and [B, D and E audit](dbt/analyses/audit_bde.sql). Use those SQL files directly in a PostgreSQL client connected to `billing_test`.

## What changed?

The snapshots command also verifies the [change report](docs/what_changed.md). Run the [summary](dbt/analyses/what_changed.sql), [obligation explanations](dbt/analyses/change_explanations.sql) and [settlement drill-through](dbt/analyses/change_drillthrough.sql) in billing_test.

## Development data

From a PowerShell session that allows local scripts, run these commands. The dev action imports the local environment and migrates only `billing_dev`. Use a fresh output path and a dedicated development database per synthetic population. The generator reuses business IDs across runs.

```powershell
.\scripts\quickstart.ps1 dev
.\.venv\Scripts\python.exe -m revenueiq.generate --output-dir data/generated/dev-42
.\.venv\Scripts\python.exe -m revenueiq.ingest data/generated/dev-42
.\.venv\Scripts\python.exe -c "from revenueiq.refresh import build; build('2026-07-08T09:00:00Z','2026-07-08T09:00:00Z',False)"
```

See the [data guide](docs/data.md), [schema](docs/data_model.md), [audit](docs/audit.md) and [progress note](docs/progress.md).
