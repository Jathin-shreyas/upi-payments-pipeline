"""Creates one day of FAKE UPI payments, with realistic problems planted on purpose.

Run it:   python generator/generate_payments.py --payments 50000

It writes three things into the output folder:
  events/          payment messages, in 5-minute files, in the order they ARRIVE
  bank_report.csv  what the bank says happened (we compare our totals with this)
  answer_key.json  the list of problems we planted, used only to mark our pipeline
"""
import argparse
import csv
import json
import random
import shutil
from datetime import datetime, timedelta
from pathlib import Path

FILE_MINUTES = 5

# How many problems to plant, as a share of all payments
DUPLICATE_RATE = 0.02  # the same payment is sent twice
LATE_RATE = 0.03  # the payment arrives 10 to 60 minutes late
BROKEN_RATE = 0.01  # a value is missing or impossible
BANK_MISMATCH_RATE = 0.002  # the bank's report disagrees with us
FAILED_RATE = 0.05  # normal: some payments simply fail

FRAUD_BURSTS = 20  # stolen accounts...
PAYMENTS_PER_BURST = 8  # ...that each make 8 payments within one minute


def make_payment(rng, number, event_time, payer=None):
    amount = min(rng.lognormvariate(5.5, 1.2), 100_000)  # many small, few large
    return {
        # The date is part of the ID, so two days never share an ID
        "payment_id": f"PAY{event_time:%Y%m%d}{number:07d}",
        "payer": payer or f"user{rng.randrange(5000):05d}@fakeupi",
        "payee": f"shop{rng.randrange(300):04d}@fakeupi",
        # Money is stored in paise as a whole number, so nothing is lost to rounding
        "amount_paise": max(100, round(amount * 100)),
        "status": "FAILED" if rng.random() < FAILED_RATE else "SUCCESS",
        "event_time": event_time.isoformat(timespec="seconds"),
    }


def break_payment(rng, payment):
    """Return a copy with one bad value."""
    field, bad_value = rng.choice(
        [("amount_paise", None), ("amount_paise", -500), ("payer", None), ("status", "???")]
    )
    return {**payment, field: bad_value}


def generate(count, day, seed=42):
    """Return (arrivals, bank_rows, answer_key). The same seed gives the same data."""
    fraud_count = FRAUD_BURSTS * PAYMENTS_PER_BURST
    if count < fraud_count * 5:
        raise ValueError(f"Use at least {fraud_count * 5} payments")

    rng = random.Random(seed)
    key = {"duplicate": [], "late": [], "broken": [], "fraud": [],
           "missing_in_bank": [], "wrong_amount_in_bank": [], "only_in_bank": []}

    # 1. Normal payments, spread over the day
    payments = [
        make_payment(rng, n, day + timedelta(seconds=rng.randrange(86_400)))
        for n in range(count - fraud_count)
    ]

    # 2. Fraud: one stolen account makes many payments within a minute
    number = len(payments)
    for burst in range(FRAUD_BURSTS):
        start = day + timedelta(seconds=rng.randrange(86_400 - 60))
        for _ in range(PAYMENTS_PER_BURST):
            when = start + timedelta(seconds=rng.randrange(60))
            payment = make_payment(rng, number, when, payer=f"stolen{burst:03d}@fakeupi")
            payments.append(payment)
            key["fraud"].append(payment["payment_id"])
            number += 1

    # 3. Decide when each payment arrives, and plant the problems
    arrivals, bank_rows = [], []
    fraud_ids = set(key["fraud"])
    for payment in payments:
        pid = payment["payment_id"]
        arrives = datetime.fromisoformat(payment["event_time"]) + timedelta(seconds=rng.randrange(1, 5))

        if pid not in fraud_ids and rng.random() < BROKEN_RATE:
            key["broken"].append(pid)
            arrivals.append((arrives, break_payment(rng, payment)))
            continue  # a broken payment gets no other problem and is not in the bank report

        if rng.random() < LATE_RATE:
            key["late"].append(pid)
            arrives += timedelta(minutes=rng.randrange(10, 61))
        arrivals.append((arrives, payment))

        if rng.random() < DUPLICATE_RATE:
            key["duplicate"].append(pid)
            arrivals.append((arrives + timedelta(seconds=rng.randrange(1, 900)), payment))

        # 4. The bank report lists successful payments only
        if payment["status"] == "SUCCESS":
            amount, chance = payment["amount_paise"], rng.random()
            if chance < BANK_MISMATCH_RATE / 2:
                key["missing_in_bank"].append(pid)
                continue
            if chance < BANK_MISMATCH_RATE:
                key["wrong_amount_in_bank"].append(pid)
                amount += 100
            bank_rows.append((pid, amount))

    for n in range(5):  # payments the bank has but we never received
        pid = f"BANKONLY{day:%Y%m%d}{n:04d}"
        key["only_in_bank"].append(pid)
        bank_rows.append((pid, 10_000))

    arrivals.sort(key=lambda item: item[0])
    return arrivals, bank_rows, key


def write_output(folder, arrivals, bank_rows, key):
    folder = Path(folder)
    events = folder / "events"
    shutil.rmtree(events, ignore_errors=True)  # clear the previous run's files
    events.mkdir(parents=True)

    files = {}
    for arrives, payment in arrivals:
        slot = arrives.replace(minute=arrives.minute // FILE_MINUTES * FILE_MINUTES, second=0)
        files.setdefault(slot, []).append(json.dumps(payment))
    for slot, lines in files.items():
        path = events / f"payments_{slot:%Y%m%d_%H%M}.json"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with open(folder / "bank_report.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["payment_id", "amount_paise"])
        writer.writerows(bank_rows)
    (folder / "answer_key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    return len(files)


def main():
    parser = argparse.ArgumentParser(description="Create fake UPI payments")
    parser.add_argument("--payments", type=int, default=50_000)
    parser.add_argument("--date", default="2026-12-27", help="YYYY-MM-DD")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", default="output")
    args = parser.parse_args()

    arrivals, bank_rows, key = generate(args.payments, datetime.fromisoformat(args.date), args.seed)
    file_count = write_output(args.output, arrivals, bank_rows, key)

    print(f"Payments created : {args.payments:,}")
    print(f"Messages sent    : {len(arrivals):,} in {file_count} files")
    print("Problems planted :")
    for name, ids in key.items():
        print(f"  {name:<22}{len(ids):>7,}")


if __name__ == "__main__":
    main()
