"""Checks that the fake data really contains the problems listed in the answer key."""
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.append(str(Path(__file__).parent.parent / "generator"))
from generate_payments import PAYMENTS_PER_BURST, generate, write_output  # noqa: E402

DAY = datetime(2026, 12, 27)
COUNT = 20_000


@pytest.fixture(scope="module")
def data():
    return generate(COUNT, DAY)


def test_same_seed_gives_same_data(data):
    assert generate(COUNT, DAY) == data
    assert generate(COUNT, DAY, seed=1) != data


def test_two_days_never_share_a_payment_id(data):
    next_day = generate(COUNT, DAY + timedelta(days=1))
    ids = [{p["payment_id"] for _, p in arrivals} for arrivals, _, _ in (data, next_day)]
    bank_ids = [{pid for pid, _ in bank} for _, bank, _ in (data, next_day)]
    assert not ids[0] & ids[1]
    assert not bank_ids[0] & bank_ids[1]


def test_every_payment_is_sent(data):
    arrivals, _, key = data
    assert len({p["payment_id"] for _, p in arrivals}) == COUNT
    assert len(arrivals) == COUNT + len(key["duplicate"])


def test_duplicates_match_the_answer_key(data):
    arrivals, _, key = data
    counts = Counter(p["payment_id"] for _, p in arrivals)
    assert {pid for pid, n in counts.items() if n > 1} == set(key["duplicate"])


def test_late_payments_match_the_answer_key(data):
    arrivals, _, key = data
    first = {}
    for arrives, p in arrivals:
        first.setdefault(p["payment_id"], arrives - datetime.fromisoformat(p["event_time"]))
    assert {pid for pid, delay in first.items() if delay >= timedelta(minutes=10)} == set(key["late"])


def test_broken_payments_match_the_answer_key(data):
    arrivals, _, key = data
    broken = {
        p["payment_id"] for _, p in arrivals
        if not p["payer"] or not p["amount_paise"] or p["amount_paise"] <= 0
        or p["status"] not in ("SUCCESS", "FAILED")
    }
    assert broken == set(key["broken"])


def test_only_fraud_accounts_make_many_payments_in_a_minute(data):
    arrivals, _, key = data
    times = defaultdict(dict)
    for _, p in arrivals:
        times[p["payer"]][p["payment_id"]] = datetime.fromisoformat(p["event_time"])
    caught = set()
    for payer, payments in times.items():
        ordered = sorted(payments.items(), key=lambda item: item[1])
        for i in range(len(ordered) - 5):
            if payer and ordered[i + 5][1] - ordered[i][1] < timedelta(minutes=1):
                caught.update(pid for pid, _ in ordered)
    assert caught == set(key["fraud"])
    assert len(caught) % PAYMENTS_PER_BURST == 0


def test_bank_differences_match_the_answer_key(data):
    arrivals, bank_rows, key = data
    broken = set(key["broken"])
    ours = {p["payment_id"]: p["amount_paise"] for _, p in arrivals
            if p["status"] == "SUCCESS" and p["payment_id"] not in broken}
    bank = dict(bank_rows)
    assert ours.keys() - bank.keys() == set(key["missing_in_bank"])
    assert bank.keys() - ours.keys() == set(key["only_in_bank"])
    assert {i for i in ours.keys() & bank.keys() if ours[i] != bank[i]} == set(key["wrong_amount_in_bank"])


def test_files_hold_every_message(data, tmp_path):
    write_output(tmp_path, *data)
    lines = [line for f in (tmp_path / "events").glob("*.json") for line in f.read_text().splitlines()]
    assert len(lines) == len(data[0])
    assert "payment_id" in json.loads(lines[0])
