"""Check the December inputs and manual answers without importing project code."""

import csv
import json
from datetime import datetime
from pathlib import Path

import pytest


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "reconciliation_cases" / "december_2025"
DEC_1 = "2025-12-01T00:00:00Z"
DEC_4 = "2025-12-04T00:00:00Z"
DEC_7 = "2025-12-07T00:00:00Z"
METRICS = ("E", "B", "P", "U", "V", "O", "X", "identity_lhs")

# Each tuple ends with the signed E - P gap. All amounts are paise.
REPORTS = {
    "dec_04_as_known_dec_04": (DEC_4, DEC_4, (360000, 300000, 170000, 60000, 0, 160000, 30000, 190000)),
    "dec_04_restated_with_dec_07_knowledge": (DEC_4, DEC_7, (360000, 300000, 270000, 60000, 0, 60000, 30000, 90000)),
    "dec_07_as_known_dec_07": (DEC_7, DEC_7, (360000, 300000, 330000, 60000, 0, 0, 30000, 30000)),
}


def read_csv(name: str) -> list[dict[str, str]]:
    with (FIXTURE / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def assert_amounts(row, expected):
    assert all(type(value) is int for value in row.values())
    assert tuple(row[key] for key in METRICS) == expected
    assert row["identity_lhs"] == row["E"] - row["P"]
    assert row["identity_rhs"] == row["U"] - row["V"] + row["O"] - row["X"]
    assert row["identity_residual"] == row["identity_lhs"] - row["identity_rhs"] == 0


@pytest.mark.parametrize("name", REPORTS)
def test_manual_cases_and_totals(name):
    document = json.loads((FIXTURE / "expected_results.json").read_text(encoding="utf-8"))
    assert (document["currency"], document["unit"]) == ("INR", "paise")
    assert sorted(s["name"] for s in document["snapshots"]) == sorted(REPORTS)
    snapshot = next(s for s in document["snapshots"] if s["name"] == name)
    cutoff, knowledge, totals = REPORTS[name]
    assert (snapshot["cutoff_at"], snapshot["knowledge_at"]) == (cutoff, knowledge)
    assert snapshot["provisional"] is (knowledge == DEC_4)
    assert snapshot["payment_feed_status"] == ("incomplete" if knowledge == DEC_4 else "complete")
    assert snapshot["payment_event_watermark"] == (DEC_1 if knowledge == DEC_4 else DEC_7)

    # Only A changes with later knowledge. Only C changes with the later cutoff.
    expected = {
        "obligation_A": (100000, 100000, 0, 0, 0, 100000, 0, 100000),
        "obligation_B": (80000, 70000, 70000, 10000, 0, 0, 0, 10000),
        "obligation_C": (60000, 60000, 0, 0, 0, 60000, 0, 60000),
        "obligation_D": (50000, 0, 0, 50000, 0, 0, 0, 50000),
        "obligation_E": (40000, 40000, 40000, 0, 0, 0, 0, 0),
        "obligation_F": (30000, 30000, 60000, 0, 0, 0, 30000, -30000),
    }
    if knowledge == DEC_7:
        expected["obligation_A"] = (100000, 100000, 100000, 0, 0, 0, 0, 0)
    if cutoff == DEC_7:
        expected["obligation_C"] = (60000, 60000, 60000, 0, 0, 0, 0, 0)

    cases = snapshot["cases"]
    assert cases.keys() == expected.keys()
    for obligation_id, amounts in expected.items():
        assert_amounts(cases[obligation_id], amounts)
    assert_amounts(snapshot["totals"], totals)
    for key, value in snapshot["totals"].items():
        assert sum(case[key] for case in cases.values()) == value


def test_due_dates_prices_discounts_and_missing_invoice():
    obligations = read_csv("obligations.csv")
    terms = read_csv("contract_terms.csv")
    discounts = read_csv("discounts.csv")
    invoices = read_csv("invoices.csv")
    for row in obligations + terms + discounts + invoices:
        assert row["occurred_at"] == row["received_at"] == DEC_1
    for row in obligations + invoices:
        assert row["billing_period_start"] == "2025-12-01"
    assert sorted((r["obligation_id"], r["subscription_id"], r["due_at"]) for r in obligations) == [
        (f"obligation_{key}", f"subscription_{key}", DEC_1) for key in "ABCDEF"
    ]
    assert sorted((r["subscription_id"], int(r["price_paise"])) for r in terms) == [
        ("subscription_A", 100000), ("subscription_B", 80000), ("subscription_C", 60000),
        ("subscription_D", 50000), ("subscription_E", 50000), ("subscription_F", 30000),
    ]
    assert all(r["valid_from"] <= "2025-12-01" < r["valid_to"] for r in terms)
    assert all(r["currency"] == "INR" for r in terms + invoices)
    assert sorted((r["subscription_id"], r["approved"], int(r["amount_paise"]),
                   r["valid_from"], r["valid_to"]) for r in discounts) == [
        ("subscription_B", "true", 10000, "2025-11-01", "2025-12-01"),
        ("subscription_E", "true", 10000, "2025-12-01", "2026-01-01"),
    ]
    assert sorted((r["invoice_id"], r["obligation_id"], int(r["total_paise"])) for r in invoices) == [
        ("invoice_A", "obligation_A", 100000), ("invoice_B", "obligation_B", 70000),
        ("invoice_C", "obligation_C", 60000), ("invoice_E", "obligation_E", 40000),
        ("invoice_F", "obligation_F", 30000),
    ]


def test_attempts_settlements_and_arrivals():
    events = read_csv("payment_events.csv")
    assert sorted((r["invoice_id"], r["event_type"], int(r["amount_paise"])) for r in events) == [
        ("invoice_A", "failed", 100000), ("invoice_A", "failed", 100000),
        ("invoice_A", "settled", 100000), ("invoice_B", "settled", 70000),
        ("invoice_C", "failed", 60000), ("invoice_C", "settled", 60000),
        ("invoice_E", "settled", 40000), ("invoice_F", "settled", 30000),
        ("invoice_F", "settled", 30000),
    ]
    late = {
        "event_A_settled": ("invoice_A", "2025-12-02T10:00:00Z", "2025-12-05T09:00:00Z"),
        "event_C_settled": ("invoice_C", "2025-12-06T10:00:00Z", "2025-12-06T10:01:00Z"),
    }
    late_by_invoice = {invoice: occurred for invoice, occurred, _ in late.values()}
    settlements = set()
    for row in events:
        event_id = row["source_event_id"]
        occurred, received = row["occurred_at"], row["received_at"]
        assert occurred.endswith("Z") and received.endswith("Z")
        assert datetime.fromisoformat(DEC_1) <= datetime.fromisoformat(occurred) <= datetime.fromisoformat(received)
        assert row["currency"] == "INR"
        if event_id in late:
            assert row["event_type"] == "settled"
            assert (row["invoice_id"], occurred, received) == late[event_id]
        else:
            assert received < DEC_4
        if row["event_type"] == "failed":
            assert occurred < late_by_invoice[row["invoice_id"]]
            assert not row["provider_settlement_id"]
        else:
            assert row["provider_settlement_id"]
            settlements.add(row["provider_settlement_id"])
    assert len(settlements) == 6
    assert late.keys() <= {row["source_event_id"] for row in events}


def test_raw_redelivery_repeats_only_a_success():
    deliveries = read_csv("raw_deliveries.csv")
    events = read_csv("payment_events.csv")
    assert len({d["raw_delivery_id"] for d in deliveries}) == len(deliveries) == 10
    assert len({e["source_event_id"] for e in events}) == len(events) == 9
    for event in events:
        assert event["provider_name"] == "synthetic_gateway"
        copies = [d for d in deliveries if d["source_event_id"] == event["source_event_id"]]
        arrivals = [event["received_at"]]
        if event["source_event_id"] == "event_A_settled":
            arrivals.append("2025-12-05T09:02:00Z")
        assert sorted(d["received_at"] for d in copies) == arrivals
        for delivery in copies:
            for field in event.keys() - {"received_at"}:
                assert delivery[field] == event[field]


@pytest.mark.parametrize("knowledge", [DEC_4, DEC_7])
def test_completeness_at_each_knowledge_time(knowledge):
    checkpoints = read_csv("source_checkpoints.csv")
    assert len(checkpoints) == 10
    rows = [row for row in checkpoints if row["checkpoint_at"] == knowledge]
    assert sorted(r["source_name"] for r in rows) == [
        "discounts", "invoices", "obligations", "payment_events", "subscription_terms"
    ]
    for row in rows:
        assert row["received_at"] == row["received_watermark"] == knowledge
        if knowledge == DEC_4 and row["source_name"] == "payment_events":
            assert (row["feed_status"], row["event_watermark"]) == ("incomplete", DEC_1)
        else:
            assert (row["feed_status"], row["event_watermark"]) == ("complete", knowledge)
