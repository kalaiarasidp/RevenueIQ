import csv
import json
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from revenueiq.generate import generate


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


@pytest.fixture
def tmp_path() -> Path:
    path = Path.cwd() / ".test-temp" / uuid.uuid4().hex
    path.mkdir(parents=True)
    return path


def test_same_seed_reproduces_observed_data_and_key(tmp_path: Path) -> None:
    first = tmp_path / "one" / "data"
    second = tmp_path / "two" / "data"
    generate(17, "2025-01", 6, 30, "faulted", first)
    generate(17, "2025-01", 6, 30, "faulted", second)
    for name in sorted(path.name for path in first.iterdir() if path.is_file()):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    first_key = first.parent / "evaluation_only" / "data_answer_key.csv"
    second_key = second.parent / "evaluation_only" / "data_answer_key.csv"
    assert first_key.read_bytes() == second_key.read_bytes()
    manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["seed"] == 17
    assert manifest["sha256"]["obligations.csv"]


def test_clean_scenario_has_no_injected_faults(tmp_path: Path) -> None:
    out = tmp_path / "clean"
    manifest = generate(8, "2025-01", 4, 12, "clean", out)
    assert manifest["scenario_counts"]["clean"] == manifest["row_counts"]["obligations.csv"]
    assert all(manifest["scenario_counts"][name] == 0 for name in manifest["scenario_counts"] if name != "clean")
    obligations = rows(out / "obligations.csv")
    invoices = rows(out / "invoices.csv")
    payments = rows(out / "payment_events.csv")
    assert len(invoices) == len(obligations)
    assert all(int(i["total_paise"]) == int(o["price_paise"]) for i, o in zip(invoices, obligations))
    assert len(payments) == len(invoices)
    assert all(p["event_type"] == "settled" for p in payments)
    assert all(len([d for d in rows(out / "raw_deliveries.csv") if d["source_event_id"] == p["source_event_id"]]) == 1
               for p in payments)


def test_seed_changes_business_history(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    generate(1, "2025-01", 5, 20, "faulted", first)
    generate(2, "2025-01", 5, 20, "faulted", second)
    assert (first / "obligations.csv").read_bytes() != (second / "obligations.csv").read_bytes()


def test_events_are_ordered_and_answer_key_is_outside_inputs(tmp_path: Path) -> None:
    out = tmp_path / "dataset"
    generate(29, "2025-01", 12, 40, "faulted", out)
    for event_row in rows(out / "payment_events.csv"):
        assert event_row["occurred_at"] <= event_row["received_at"]
    assert not any("answer" in name or "case_class" in name for name in
                   [field for row in rows(out / "obligations.csv") for field in row])
    assert (out.parent / "evaluation_only" / "dataset_answer_key.csv").exists()

def test_controls_share_history_and_refunds_link_to_real_charges(tmp_path):
    clean, faulted = tmp_path / "control", tmp_path / "observed"
    generate(42, "2025-01", 18, 100, "clean", clean)
    report = generate(42, "2025-01", 18, 100, "faulted", faulted)
    for name in ("customers", "subscriptions", "contract_terms", "usage", "obligations"):
        assert (clean / (name+".csv")).read_bytes() == (faulted / (name+".csv")).read_bytes()
    assert all(report["scenario_counts"].values())
    events = rows(faulted / "payment_events.csv")
    charges = {r["provider_settlement_id"]:r for r in events if r["event_type"]=="settled"}
    for row in events:
        if row["event_type"] == "refunded":
            charge = charges[row["original_settlement_id"]]
            assert row["refund_id"] and row["invoice_id"] == charge["invoice_id"]
            assert 0 < int(row["amount_paise"]) < int(charge["amount_paise"])
    for path in faulted.glob("*.csv"):
        with path.open() as stream:
            assert not {"case_class","expected_amount_paise","case_amount_paise"} & set(next(csv.reader(stream)))

