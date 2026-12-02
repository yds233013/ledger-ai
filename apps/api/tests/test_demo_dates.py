"""The generated demo history must look like real time passing."""

from __future__ import annotations

import random
from datetime import date

from ledgerai.services.demo_data import (
    DEMO_DENSITY,
    DEMO_MONTHS_OF_HISTORY,
    RECURRING,
    build_transactions,
)


def _rows(today: date) -> list:
    rng = random.Random(7)  # noqa: S311 - synthetic data, not security
    return build_transactions(rng, today, DEMO_MONTHS_OF_HISTORY, DEMO_DENSITY)


def test_no_row_is_dated_after_today() -> None:
    today = date(2026, 12, 2)
    assert max(row["date"] for row in _rows(today)) <= today


def test_bills_not_yet_due_are_left_out_not_moved_to_today() -> None:
    """On the 2nd only the bill due on the 2nd exists; rent (due the 23rd) was
    once clamped onto the 2nd with every other bill."""
    today = date(2026, 12, 2)
    names = {description for description, _amount, _freq in RECURRING}
    this_month = [
        row for row in _rows(today)
        if row["date"].month == 12 and row["description"] in names
    ]
    assert [row["description"] for row in this_month] == ["NETFLIX.COM"]


def test_a_full_month_still_has_every_bill() -> None:
    today = date(2026, 12, 2)
    names = {description for description, _amount, _freq in RECURRING}
    november = {
        row["description"] for row in _rows(today)
        if row["date"].month == 11 and row["description"] in names
    }
    assert november == names


def test_two_days_into_a_month_hold_about_two_days_of_purchases() -> None:
    """A full month has roughly 25 everyday purchases at demo density; the
    2nd of the month must not hold all of them."""
    today = date(2026, 12, 2)
    names = {description for description, _amount, _freq in RECURRING}
    everyday = [
        row for row in _rows(today)
        if row["date"].month == 12 and row["description"] not in names and row["cents"] < 0
    ]
    assert len(everyday) <= 6
