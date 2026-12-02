"""Rule and keyword matching is on whole words, as banks print them."""

from __future__ import annotations

from datetime import date

import pytest

from ledgerai.services.categorize.base import CategorizationContext, TransactionCandidate
from ledgerai.services.categorize.rules import RuleCategorizer, build_merchant_rule_index
from ledgerai.services.categorize.taxonomy import system_merchant_rules
from ledgerai.services.normalize import extract_merchant, merchant_key, normalize_description

CONTEXT = CategorizationContext(
    merchant_rules=build_merchant_rule_index(
        [(rule.pattern, rule.category_slug) for rule in system_merchant_rules()]
    )
)


def categorize(text: str, cents: int = -1000) -> str:
    merchant = extract_merchant(text)
    candidate = TransactionCandidate(
        merchant=merchant, merchant_key=merchant_key(merchant),
        normalized_description=normalize_description(text),
        amount_cents=cents, posted_date=date(2026, 11, 3),
    )
    return RuleCategorizer().categorize(candidate, CONTEXT).category_slug


@pytest.mark.parametrize(
    ("statement_text", "slug"),
    [
        ("WHOLEFDS MKT #10233", "groceries"),
        ("TRADER JOE S #552", "groceries"),
        ("AMZN Mktp US*2K4L19Q72", "shopping"),
        ("WAL-MART #2316", "shopping"),
        ("APPLE.COM/BILL", "subscriptions"),
        ("MCDONALD'S F12345", "dining"),
        ("UBER *EATS PENDING", "dining"),
        ("UBER *TRIP HELP.UBER.COM", "transport"),
        ("EXXONMOBIL 4789", "transport"),
        ("PG&E/EZ-PAY", "utilities"),
        ("AT&T *PAYMENT", "utilities"),
        ("STEAMGAMES.COM 4259522985", "entertainment"),
        ("COSTCO WHSE #0482", "groceries"),
        ("STARBUCKS STORE 05813", "dining"),
    ],
)
def test_real_statement_spellings(statement_text: str, slug: str) -> None:
    assert categorize(statement_text) == slug


@pytest.mark.parametrize(
    ("statement_text", "not_slug"),
    [
        ("PAYMENT THANK YOU-MOBILE", "transport"),   # "mobil" inside "mobile"
        ("NECTAR SLEEP", "transport"),               # "cta" inside "nectar"
        ("TROLLEY SQUARE MALL", "transport"),        # "toll" inside "trolley"
        ("CURRENT INC", "housing"),                  # "rent" inside "current"
    ],
)
def test_a_pattern_inside_another_word_does_not_match(statement_text: str, not_slug: str) -> None:
    assert categorize(statement_text) != not_slug


def test_a_card_payment_is_a_transfer() -> None:
    assert categorize("PAYMENT THANK YOU-MOBILE", 50000) == "transfers"
