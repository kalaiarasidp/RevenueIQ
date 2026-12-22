"""Generate independent synthetic contracts and observed billing feeds."""
import argparse
import csv
import hashlib
import json
import random
from calendar import monthrange
from collections import Counter
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from revenueiq import __version__

UTC = timezone.utc
CASES = ("missing_invoice", "expired_discount", "partial_payment", "late_event",
         "repeated_delivery", "duplicate_charge", "valid_discount", "approved_credit",
         "partial_refund", "successful_retry")
PAYMENT = "provider_name source_event_id provider_settlement_id invoice_id event_type amount_paise currency occurred_at received_at ingestion_batch_id refund_id original_settlement_id"
FIELDS = {
    "customers": "customer_id created_at",
    "subscriptions": "subscription_id customer_id cohort_month renewal_day anniversary_at",
    "contract_terms": "subscription_id plan_id price_paise currency valid_from valid_to source_event_id event_type occurred_at received_at ingestion_batch_id",
    "obligations": "obligation_id subscription_id billing_period_start price_paise due_at source_event_id event_type occurred_at received_at ingestion_batch_id",
    "invoices": "invoice_id obligation_id billing_period_start total_paise currency source_event_id event_type occurred_at received_at ingestion_batch_id",
    "discounts": "discount_id subscription_id amount_paise approved valid_from valid_to source_event_id event_type occurred_at received_at ingestion_batch_id",
    "approved_credits": "credit_id obligation_id amount_paise approval_reference approved_at recorded_at",
    "payment_events": PAYMENT,
    "raw_deliveries": PAYMENT + " raw_delivery_id",
    "usage": "obligation_id week_start units",
    "source_checkpoints": "source_name checkpoint_at event_watermark received_watermark feed_status details received_at",
}


def add_months(day, count):
    year, m = divmod(day.year * 12 + day.month - 1 + count, 12)
    last = monthrange(year, m + 1)[1]
    end = day.day == monthrange(day.year, day.month)[1]
    return date(year, m + 1, last if end else min(day.day, last))


def stamp(value):
    if type(value) is date:
        value = datetime(value.year, value.month, value.day, 9, tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


def history(rng, start, months):
    cohort = rng.randrange(months)
    month = add_months(start, cohort)
    anchor = month.replace(day=min(rng.choice([1, 5, 15, 28, 30, 31]), monthrange(month.year, month.month)[1]))
    plan = rng.randrange(3)
    periods = []
    for age in range(months - cohort):
        due = add_months(anchor, age)
        if age and rng.random() < min(.08 + .003 * age, .2):
            periods.append((due, plan, None))
            break
        if age and rng.random() < .12:
            plan = (plan + 1) % 3
        base = rng.randint(30, 120)
        usage = [int(base * scale * rng.uniform(.85, 1.15)) for scale in (1, 1.25, 1, .8)]
        periods.append((due, plan, usage))
    return anchor, periods


def generate(seed, start_month, months, customers, scenario, output_dir):
    if months < 1 or customers < 1 or scenario not in ("clean", "faulted"):
        raise ValueError("Use positive counts and clean or faulted")
    start = date.fromisoformat(start_month + "-01")
    rng, faults, ids = (random.Random(f"{seed}/{stream}") for stream in ("history", "cases", "events"))
    counts = Counter(dict.fromkeys((*CASES, "clean", "overlap"), 0))
    rows = Counter(dict.fromkeys(FIELDS, 0))
    key = output_dir.parent / "evaluation_only" / (output_dir.name + "_answer_key.csv")
    if key.exists() or (output_dir.exists() and any(output_dir.iterdir())):
        raise FileExistsError("Choose an unused output directory")
    output_dir.mkdir(parents=True, exist_ok=True)
    key.parent.mkdir(exist_ok=True)
    with ExitStack() as stack:
        def writer(path, fields):
            stream = stack.enter_context(path.open("x", newline="", encoding="utf-8"))
            table = csv.DictWriter(stream, fieldnames=fields.split(), lineterminator="\n")
            table.writeheader()
            return table

        tables = {name: writer(output_dir / (name + ".csv"), fields) for name, fields in FIELDS.items()}
        answers = writer(key, "obligation_id case_class expected_amount_paise case_amount_paise event_at received_at")

        def write(name, *values):
            tables[name].writerow(dict(zip(tables[name].fieldnames, values, strict=True)))
            rows[name] += 1

        def uid():
            return f"{ids.getrandbits(96):024x}"

        for index in range(customers):
            # Finish each customer's entire lifecycle before drawing any faults.
            anchor, periods = history(rng, start, months)
            cid, sub = f"cus_{index}", f"sub_{index}"
            write("customers", cid, stamp(anchor - timedelta(days=7)))
            write("subscriptions", sub, cid, anchor.replace(day=1), anchor.day, stamp(anchor))
            for due, plan, usage in periods:
                month = due.replace(day=1)
                oid = f"obl_{index}_{month:%Y%m}"
                price = (39900, 79900, 129900)[plan]
                scheduled = stamp(due - timedelta(days=2))
                batch = f"batch_{month:%Y%m}"
                write("contract_terms", sub, f"plan_{plan}", price, "INR", due, add_months(month, 1),
                      f"term_{oid}", "cancelled" if usage is None else "terms_published", scheduled, scheduled, batch)
                if usage is None:
                    continue
                write("obligations", oid, sub, month, price, stamp(due), f"schedule_{oid}", "scheduled", scheduled, scheduled, batch)
                for week, units in enumerate(usage):
                    write("usage", oid, due + timedelta(days=7 * week), units)
                case = faults.choice(CASES) if scenario == "faulted" and faults.random() < .34 else "clean"
                late = case == "late_event"
                if case not in ("missing_invoice", "late_event", "clean") and faults.random() < .12:
                    late = True
                    counts["overlap"] += 1
                    counts["late_event"] += 1
                counts[case] += 1
                expected = billed = price
                adjustment = 0
                if case in ("valid_discount", "expired_discount"):
                    adjustment = min(10000, price // 4)
                    valid = case == "valid_discount"
                    write("discounts", uid(), sub, adjustment, True,
                          due if valid else due - timedelta(days=1),
                          due + timedelta(days=1) if valid else due,
                          uid(), "discount_terms_received", scheduled, scheduled, batch)
                    billed -= adjustment
                    if valid:
                        expected -= adjustment
                if case == "approved_credit":
                    adjustment = 5000
                    expected -= adjustment
                    billed -= adjustment
                    write("approved_credits", uid(), oid, adjustment, uid(), scheduled, scheduled)
                at = datetime.fromisoformat(stamp(due)) + timedelta(hours=3)
                invoice = f"inv_{oid}"
                event_at = received = scheduled
                if case == "missing_invoice":
                    adjustment = expected
                else:
                    write("invoices", invoice, oid, month, billed, "INR", uid(), "invoice_issued", scheduled, scheduled, batch)
                    payment = billed // 2 if case == "partial_payment" else billed
                    events = [("settled", payment, at)]
                    if case == "successful_retry":
                        events = [("failed", billed, at), ("settled", billed, at + timedelta(hours=1))]
                    if case == "duplicate_charge":
                        events.append(("settled", billed, at + timedelta(minutes=1)))
                    if case == "partial_refund":
                        events.append(("refunded", billed // 4, at + timedelta(days=1)))
                    original = ""
                    for kind, amount, occurred in events:
                        settlement = uid() if kind == "settled" else ""
                        arrival = occurred + (timedelta(days=3) if late else timedelta(minutes=10))
                        event_at, received = stamp(occurred), stamp(arrival)
                        event = ["synthetic_gateway", uid(), settlement, invoice, kind, amount, "INR",
                                 event_at, received, batch, uid() if kind == "refunded" else "",
                                 original if kind == "refunded" else ""]
                        write("payment_events", *event)
                        write("raw_deliveries", *event, uid())
                        if case == "repeated_delivery":
                            event[8] = stamp(arrival + timedelta(minutes=2))
                            write("raw_deliveries", *event, uid())
                        original = settlement
                    if case != "clean" and not adjustment:
                        adjustment = billed - payment if case == "partial_payment" else amount
                label = case + ("+late_event" if late and case != "late_event" else "")
                answers.writerow(dict(zip(answers.fieldnames, (oid, label, expected, adjustment, event_at, received))))
        end = stamp(add_months(start, months) + timedelta(days=7))
        for source in ("subscription_terms", "obligations", "discounts", "invoices", "payment_events", "approved_credits"):
            write("source_checkpoints", source, end, end, end, "complete", "Synthetic close", end)

    def digest(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    manifest = dict(seed=seed, generator_version=__version__, scenario=scenario, start_month=start_month,
                    months=months, customers=customers, scenario_counts=counts,
                    row_counts={k + ".csv": v for k, v in rows.items()},
                    sha256={p.name: digest(p) for p in sorted(output_dir.glob("*.csv"))})
    (output_dir / "manifest.json").write_bytes((json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode())
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--start-month", default="2025-01")
    parser.add_argument("--months", type=int, default=18)
    parser.add_argument("--customers", type=int, default=500)
    parser.add_argument("--scenario", choices=("clean", "faulted"), default="faulted")
    parser.add_argument("--output-dir", type=Path, default=Path("data/generated"))
    args = parser.parse_args()
    manifest = generate(args.seed, args.start_month, args.months, args.customers, args.scenario, args.output_dir)
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
