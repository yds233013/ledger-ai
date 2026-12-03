"""Typed follow-ups: only what the follow-up names changes."""

from __future__ import annotations

from datetime import date

import pytest

from ledgerai.services.analysis.follow_up import looks_like_follow_up, merge_follow_up
from ledgerai.services.analysis.plan import AnalysisPlan, Direction, GroupBy, Intent
from ledgerai.services.analysis.planner_rules import RulePlanner, UserVocabulary

TODAY = date(2026, 12, 3)
FIRST = "How much did I spend on groceries in October?"


@pytest.fixture
def vocab() -> UserVocabulary:
    return UserVocabulary(
        category_slugs={
            "groceries": "Groceries",
            "dining": "Dining & Restaurants",
            "income": "Income",
            "transfers": "Transfers & Payments",
        },
        merchants=["Whole Foods MKT", "Blue Bottle Coffee", "Trader Joe's"],
        account_names={"a1": "Amex Gold", "a2": "Everyday Checking"},
        account_types={"a1": "credit", "a2": "checking"},
    )


def first_plan(vocab: UserVocabulary, question: str = FIRST) -> AnalysisPlan:
    return RulePlanner().plan(question, vocab, TODAY)[0]


def follow(vocab: UserVocabulary, text: str, previous: AnalysisPlan | None = None):
    previous = previous or first_plan(vocab)
    merged = merge_follow_up(previous, FIRST, text, vocab, TODAY)
    assert merged is not None, text
    return merged


def test_new_period_keeps_the_category(vocab: UserVocabulary) -> None:
    plan, explanation = follow(vocab, "what about November?")
    assert plan.filters.category_slugs == ["groceries"]
    assert plan.date_range.start == date(2026, 11, 1)
    assert plan.date_range.end == date(2026, 11, 30)
    joined = " ".join(explanation.assumptions)
    assert "period → November 2026" in joined
    assert "Groceries" in joined and FIRST in joined


def test_new_category_keeps_the_period(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "and dining?")
    assert plan.filters.category_slugs == ["dining"]
    assert plan.date_range.start == date(2026, 10, 1)


def test_naming_a_merchant_replaces_the_category(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "only Trader Joe's")
    assert plan.filters.merchants == ["Trader Joe's"]
    assert plan.filters.category_slugs == []


def test_an_account_narrows_without_dropping_the_subject(vocab: UserVocabulary) -> None:
    plan, explanation = follow(vocab, "only on my Amex")
    assert plan.filters.account_ids == ["a1"]
    assert plan.filters.category_slugs == ["groceries"]
    assert "account: Amex Gold" in explanation.matched_filters


def test_all_accounts_clears_the_account(vocab: UserVocabulary) -> None:
    on_amex, _ = follow(vocab, "only on my Amex")
    plan, _ = follow(vocab, "across all accounts", previous=on_amex)
    assert plan.filters.account_ids == []
    assert plan.filters.category_slugs == ["groceries"]


def test_in_total_clears_the_subject_but_not_the_period(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "and in total?")
    assert plan.filters.category_slugs == []
    assert plan.date_range.start == date(2026, 10, 1)


def test_a_new_shape_keeps_the_filters(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "break it down by merchant")
    assert plan.intent == Intent.BREAKDOWN
    assert plan.group_by == GroupBy.MERCHANT
    assert plan.filters.category_slugs == ["groceries"]
    assert plan.date_range.start == date(2026, 10, 1)


def test_trend_without_a_period_looks_back_six_months(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "show me the trend")
    assert plan.intent == Intent.TREND
    assert plan.group_by == GroupBy.MONTH
    assert plan.date_range.start == date(2026, 5, 1)
    assert plan.filters.category_slugs == ["groceries"]


def test_comparison_follows_the_new_period(vocab: UserVocabulary) -> None:
    compared = first_plan(vocab, "groceries in October compared to the month before")
    assert compared.intent == Intent.COMPARISON
    plan, _ = follow(vocab, "what about November?", previous=compared)
    assert plan.intent == Intent.COMPARISON
    assert plan.compare_to is not None
    assert plan.compare_to.start == date(2026, 10, 1)


def test_average_changes_only_the_measure(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "what's the average?")
    assert plan.metric.value == "avg"
    assert plan.filters.category_slugs == ["groceries"]


def test_income_flips_direction(vocab: UserVocabulary) -> None:
    plan, _ = follow(vocab, "and my income?")
    assert plan.direction == Direction.INCOME


def test_unknown_name_says_so_and_changes_nothing_else(vocab: UserVocabulary) -> None:
    plan, explanation = follow(vocab, "what about Starbucks in November?")
    assert plan.filters.category_slugs == ["groceries"]
    assert any("starbucks" in a for a in explanation.assumptions)


def test_text_naming_nothing_is_planned_fresh(vocab: UserVocabulary) -> None:
    assert merge_follow_up(first_plan(vocab), FIRST, "really?", vocab, TODAY) is None


def test_a_full_new_question_is_planned_fresh(vocab: UserVocabulary) -> None:
    question = "Show me my spending trend over the last 6 months please"
    assert not looks_like_follow_up(question)
    assert merge_follow_up(first_plan(vocab), FIRST, question, vocab, TODAY) is None


@pytest.mark.parametrize(
    "text", ["what about November?", "and dining", "only on my Amex", "same for last year"]
)
def test_follow_up_detection(text: str) -> None:
    assert looks_like_follow_up(text)


def test_chained_follow_ups_build_on_each_other(vocab: UserVocabulary) -> None:
    step1, _ = follow(vocab, "what about November?")
    step2, _ = follow(vocab, "only on my Amex", previous=step1)
    step3, _ = follow(vocab, "and dining?", previous=step2)
    assert step3.filters.category_slugs == ["dining"]
    assert step3.filters.account_ids == ["a1"]
    assert step3.date_range.start == date(2026, 11, 1)
