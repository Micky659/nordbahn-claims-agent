"""The charter-as-code is the ground truth for every reference answer, so it is tested on its own."""

import pytest

from railclaim.tools import compensation, lookup_trip, search_charter


@pytest.mark.parametrize("price,delay,cause,expected", [
    (84.50, 77, "operator", ("compensation", 21.13)),   # 21.125 rounds half up
    (129.99, 205, "operator", ("compensation", 65.00)),  # 64.995 rounds half up
    (45.00, 60, "operator", ("compensation", 11.25)),   # 60 min is in the 25% band
    (79.90, 120, "operator", ("compensation", 39.95)),  # 120 min is in the 50% band
    (70.00, 59, "operator", ("none", 0.0)),
    (15.99, 73, "operator", ("compensation", 4.00)),    # exactly the minimum payout is paid
    (15.96, 79, "operator", ("none", 3.99)),            # just below the minimum
    (89.00, 134, "exceptional", ("none", 0.0)),
])
def test_compensation(price, delay, cause, expected):
    res = compensation(price, delay, cause)
    assert (res["decision"], res["amount_eur"]) == expected


def test_cancellation_refund_ignores_exceptional_causes():
    assert compensation(45.50, 0, "exceptional", cancelled=True, travelled=False)["decision"] == "refund"


def test_claim_deadline():
    assert compensation(74, 131, travel_date="2026-01-10", claim_date="2026-05-02")["decision"] == "none"
    assert compensation(60, 92, travel_date="2026-02-25", claim_date="2026-05-20")["amount_eur"] == 15.0


def test_lookup_normalises_train_numbers_and_reports_misses():
    assert lookup_trip.__wrapped__("nb512", "2026-03-12")["delay_min"] == 77
    assert "error" in lookup_trip.__wrapped__("NB 999", "2026-03-12")


def test_charter_search_finds_the_deadline_rule():
    ids = [s["id"] for s in search_charter.__wrapped__("claim deadline days")]
    assert ids[0] == "charter-7"
