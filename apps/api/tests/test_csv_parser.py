"""Real bank export layouts, each holding the same eight transactions.

Six purchases ($222.65 out) and two inflows ($2,489.99 in). Whatever the
bank's layout and sign convention, the import must come out the same.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from ledgerai.security.validators import ValidationError, validate_csv_structure
from ledgerai.services.csv_parser import parse_statement_csv

EXPORTS = Path(__file__).parent / "fixtures" / "bank_exports"
OUT_CENTS, IN_CENTS = 22265, 248999


@pytest.mark.parametrize(
    "name",
    ["chase_card", "chase_checking", "bofa_checking", "amex", "capital_one",
     "wells_fargo", "discover", "us_bank"],
)
def test_every_bank_layout_imports_the_same_eight_transactions(name: str) -> None:
    data = (EXPORTS / f"{name}.csv").read_bytes()
    validate_csv_structure(data)  # the upload-time check must accept it too
    result = parse_statement_csv(data)

    assert result.errors == []
    assert len(result.rows) == 8
    assert -sum(r.amount_cents for r in result.rows if r.amount_cents < 0) == OUT_CENTS
    assert sum(r.amount_cents for r in result.rows if r.amount_cents > 0) == IN_CENTS
    assert {r.posted_date for r in result.rows} >= {date(2026, 11, 3), date(2026, 11, 25)}
    starbucks = next(r for r in result.rows if "STARBUCKS" in r.raw_description)
    assert starbucks.amount_cents == -645


def test_bank_of_america_summary_block_and_balance_line_are_not_transactions() -> None:
    result = parse_statement_csv((EXPORTS / "bofa_checking.csv").read_bytes())
    assert all("balance" not in r.raw_description.lower() for r in result.rows)


def test_amex_flip_is_recorded_in_the_mapping() -> None:
    result = parse_statement_csv((EXPORTS / "amex.csv").read_bytes())
    assert "flipped" in result.header_mapping["sign"]


def test_us_bank_uses_name_not_the_boilerplate_memo() -> None:
    result = parse_statement_csv((EXPORTS / "us_bank.csv").read_bytes())
    assert result.rows[0].raw_description == "STARBUCKS STORE 05813"


def test_a_savings_account_of_mostly_deposits_is_not_flipped() -> None:
    data = (
        b"Date,Description,Amount\n"
        b"2026-11-01,DEPOSIT FROM CHECKING,500.00\n"
        b"2026-11-15,DEPOSIT FROM CHECKING,500.00\n"
        b"2026-11-30,INTEREST PAID,1.23\n"
        b"2026-11-20,TRANSFER TO CHECKING,-200.00\n"
    )
    result = parse_statement_csv(data)
    assert sum(r.amount_cents for r in result.rows) == 80123
    assert "sign" not in result.header_mapping


def test_a_plain_signed_file_keeps_its_row_numbers() -> None:
    """The dedupe hash includes the row number, so files imported before this
    parser must still number their rows 0, 1, 2… with blank lines not counted."""
    data = b"Date,Description,Amount\n2026-11-01,A COFFEE,-4.00\n\n2026-11-02,B COFFEE,-5.00\n"
    result = parse_statement_csv(data)
    assert [r.row_index for r in result.rows] == [0, 1]


def test_a_file_with_no_recognizable_columns_is_refused_with_a_reason() -> None:
    with pytest.raises(ValidationError, match="date, description and amount"):
        validate_csv_structure(b"foo,bar\nx,y\nz,w\n")
