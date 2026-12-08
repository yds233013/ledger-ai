"""The Ask Ledger pipeline: plan contract, date resolution, and the guarantee
that no number reaches the user without having been computed."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from ledgerai.services.analysis.charts import build_chart
from ledgerai.services.analysis.dates import previous_period, resolve_date_phrase
from ledgerai.services.analysis.executor import ComparisonResult, ExecutionResult, GroupedRow
from ledgerai.services.analysis.narrate import (
    advice_response,
    build_narration,
    is_advice_request,
    verify_numeric_claims,
)
from ledgerai.services.analysis.plan import (
    AnalysisPlan,
    ChartHint,
    DateRange,
    Direction,
    Filters,
    GroupBy,
    Intent,
)
from ledgerai.services.analysis.planner_rules import RulePlanner, UserVocabulary

TODAY = date(2026, 8, 26)


@pytest.fixture
def vocab() -> UserVocabulary:
    return UserVocabulary(
        category_slugs={
            "groceries": "Groceries",
            "dining": "Dining & Restaurants",
            "transport": "Transport",
            "subscriptions": "Subscriptions",
            "income": "Income",
            "transfers": "Transfers & Payments",
            "fees": "Fees & Charges",
        },
        merchants=["Whole Foods MKT", "Blue Bottle Coffee", "Netflix.com", "Uber"],
    )


# --- the plan contract ----------------------------------------------------


def test_plan_rejects_unknown_fields() -> None:
    """A hallucinated field must fail loudly rather than be ignored."""
    with pytest.raises(ValidationError):
        AnalysisPlan(
            intent=Intent.TOTAL,
            date_range=DateRange(start=TODAY, end=TODAY, label="today"),
            drop_table="transactions",
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"intent": Intent.COMPARISON},                       # no compare_to
        {"intent": Intent.BREAKDOWN},                        # no group_by
        {"intent": Intent.TREND, "group_by": GroupBy.MERCHANT},  # wrong grouping
        {"intent": Intent.TOTAL, "limit": 5000},             # limit out of range
    ],
)
def test_plan_rejects_incoherent_shapes(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        AnalysisPlan(date_range=DateRange(start=TODAY, end=TODAY, label="today"), **kwargs)


def test_plan_fingerprint_is_stable_and_content_sensitive() -> None:
    base = AnalysisPlan(
        intent=Intent.TOTAL, date_range=DateRange(start=TODAY, end=TODAY, label="today")
    )
    same = AnalysisPlan(
        intent=Intent.TOTAL, date_range=DateRange(start=TODAY, end=TODAY, label="today")
    )
    different = base.model_copy(update={"filters": Filters(category_slugs=["dining"])})
    assert base.fingerprint() == same.fingerprint()
    assert base.fingerprint() != different.fingerprint()


# --- date resolution -------------------------------------------------------


@pytest.mark.parametrize(
    ("phrase", "start", "end"),
    [
        ("last month", date(2026, 7, 1), date(2026, 7, 31)),
        ("this month", date(2026, 8, 1), date(2026, 8, 26)),
        ("last year", date(2025, 1, 1), date(2025, 12, 31)),
        ("Q2", date(2026, 4, 1), date(2026, 6, 30)),
        ("in March", date(2026, 3, 1), date(2026, 3, 31)),
        ("the last 90 days", date(2026, 5, 29), date(2026, 8, 26)),
    ],
)
def test_date_phrases(phrase: str, start: date, end: date) -> None:
    resolved = resolve_date_phrase(phrase, TODAY)
    assert (resolved.start, resolved.end) == (start, end)


def test_named_month_in_the_future_resolves_to_last_year() -> None:
    """Asked in August, "December" means last December."""
    assert resolve_date_phrase("December spending", TODAY).start == date(2025, 12, 1)


def test_missing_period_defaults_visibly() -> None:
    resolved = resolve_date_phrase("how much on coffee", TODAY)
    assert "no period specified" in resolved.label


def test_previous_period_of_a_month_is_the_previous_calendar_month() -> None:
    """A 31-day month must compare against a 30-day month, not 31 days back."""
    july = resolve_date_phrase("last month", TODAY)
    june = previous_period(july)
    assert (june.start, june.end) == (date(2026, 6, 1), date(2026, 6, 30))


# --- the deterministic planner ---------------------------------------------


def test_planner_works_without_any_api_key(vocab: UserVocabulary) -> None:
    plan, explanation = RulePlanner().plan(
        "How much did I spend on groceries last month compared to the month before?",
        vocab,
        TODAY,
    )
    assert plan.intent == Intent.COMPARISON
    assert plan.filters.category_slugs == ["groceries"]
    assert plan.compare_to is not None
    assert "Groceries" in explanation.matched_filters[0]


@pytest.mark.parametrize(
    ("question", "intent"),
    [
        ("Break down my spending by category for July", Intent.BREAKDOWN),
        ("Show me my spending trend over the last 6 months", Intent.TREND),
        ("What are my top 5 merchants this year?", Intent.TOP_N),
        ("Show me all my Blue Bottle Coffee transactions", Intent.SEARCH),
        ("Which charges repeat every month?", Intent.RECURRING),
        ("How much did I spend in total this month?", Intent.TOTAL),
    ],
)
def test_intent_classification(question: str, intent: Intent, vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan(question, vocab, TODAY)
    assert plan.intent == intent


def test_trend_question_does_not_add_a_text_filter(vocab: UserVocabulary) -> None:
    """Deriving a description filter from a trend question would silently
    reduce the aggregate to rows containing the word "trend"."""
    plan, _ = RulePlanner().plan("Show me my spending trend over 6 months", vocab, TODAY)
    assert plan.filters.text_query is None


def test_merchant_match_beats_its_category(vocab: UserVocabulary) -> None:
    """"Blue Bottle Coffee" is a merchant filter, not the whole Dining category."""
    plan, _ = RulePlanner().plan("Show me all my Blue Bottle Coffee transactions", vocab, TODAY)
    assert plan.filters.merchants == ["Blue Bottle Coffee"]
    assert plan.filters.category_slugs == []


def test_a_dotted_merchant_name_beats_its_category_synonym() -> None:
    """"amazon" is also a Shopping synonym; the user's own Amazon.com merchant
    must win, or the answer quietly covers every shopping transaction."""
    vocab = UserVocabulary(category_slugs={"shopping": "Shopping"}, merchants=["Amazon.com"])
    plan, _ = RulePlanner().plan("What did I spend at Amazon this year?", vocab, TODAY)
    assert plan.filters.merchants == ["Amazon.com"]
    assert plan.filters.category_slugs == []


def test_bare_food_means_groceries_and_dining(vocab: UserVocabulary) -> None:
    """Ignoring "food" answered with total spending across everything."""
    plan, _ = RulePlanner().plan("How much did I spend on food last month?", vocab, TODAY)
    assert sorted(plan.filters.category_slugs) == ["dining", "groceries"]


def test_food_delivery_stays_dining_only(vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan("How much on food delivery last month?", vocab, TODAY)
    assert plan.filters.category_slugs == ["dining"]


def test_whole_foods_is_a_merchant_not_the_food_umbrella(vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan("How much at Whole Foods last month?", vocab, TODAY)
    assert plan.filters.merchants == ["Whole Foods MKT"]
    assert plan.filters.category_slugs == []


def test_transfers_excluded_by_default(vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan("how much did I spend last month", vocab, TODAY)
    assert plan.filters.exclude_transfers


def test_income_questions_flip_direction(vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan("How much income did I earn this year?", vocab, TODAY)
    assert plan.direction == Direction.INCOME


# --- narration and the numeric guard ---------------------------------------


def result_fixture() -> ExecutionResult:
    result = ExecutionResult(total_cents=48273, transaction_count=12, metric_label="Total")
    result.rows = [GroupedRow("Whole Foods MKT", 28100, 6), GroupedRow("Trader Joes", 20173, 6)]
    result.comparison = ComparisonResult(48273, 51200, "last month", "June 2026")
    return result


def test_narration_only_uses_computed_numbers() -> None:
    plan = AnalysisPlan(
        intent=Intent.TOTAL, date_range=DateRange(start=TODAY, end=TODAY, label="last month")
    )
    narration = build_narration(plan, result_fixture(), {"groceries": "Groceries"})
    verified, unverified = verify_numeric_claims(narration, result_fixture())
    assert verified, f"template narration produced unverifiable numbers: {unverified}"


def test_fabricated_number_is_caught() -> None:
    """This is the guard that makes the no-LLM-arithmetic claim structural."""
    text = "Your spending was $482.73 across 12 transactions, and you saved $1,204.99 overall."
    verified, unverified = verify_numeric_claims(text, result_fixture())
    assert not verified
    assert "1204.99" in unverified


def test_years_and_small_counts_are_not_treated_as_claims() -> None:
    verified, _ = verify_numeric_claims("During 2026 you had 12 transactions.", result_fixture())
    assert verified


def test_empty_result_narration_explains_itself() -> None:
    plan = AnalysisPlan(
        intent=Intent.TOTAL, date_range=DateRange(start=TODAY, end=TODAY, label="last month")
    )
    narration = build_narration(plan, ExecutionResult(), {})
    assert "No spending" in narration
    assert "last month" in narration


def test_singular_transaction_is_not_pluralized() -> None:
    plan = AnalysisPlan(
        intent=Intent.TOTAL, date_range=DateRange(start=TODAY, end=TODAY, label="last month")
    )
    single = ExecutionResult(total_cents=1000, transaction_count=1)
    assert "1 transaction." in build_narration(plan, single, {})


@pytest.mark.parametrize(
    "question",
    [
        "should I invest in index funds?",
        "what stocks should I buy",
        "is it worth cancelling netflix",
        "how should I pay off my debt",
    ],
)
def test_advice_requests_are_detected(question: str) -> None:
    assert is_advice_request(question)


@pytest.mark.parametrize(
    "question",
    ["how much did I spend on groceries?", "show me my top merchants", "spending by category"],
)
def test_analysis_questions_are_not_mistaken_for_advice(question: str) -> None:
    assert not is_advice_request(question)


def test_advice_response_declines_without_recommending() -> None:
    text = advice_response("should I invest?")
    assert "doesn't give financial advice" in text
    assert "$" not in text


# --- charts ----------------------------------------------------------------


def test_time_series_always_renders_as_a_line() -> None:
    plan = AnalysisPlan(
        intent=Intent.TREND,
        date_range=DateRange(start=date(2026, 1, 1), end=TODAY, label="2026"),
        group_by=GroupBy.MONTH,
        chart_hint=ChartHint.PIE,  # deliberately wrong hint
    )
    result = ExecutionResult(total_cents=1000, transaction_count=2)
    result.rows = [GroupedRow("2026-01", 500, 1), GroupedRow("2026-02", 500, 1)]
    assert build_chart(plan, result).kind == "line"


def test_pie_downgrades_to_bar_when_there_are_too_many_slices() -> None:
    plan = AnalysisPlan(
        intent=Intent.BREAKDOWN,
        date_range=DateRange(start=date(2026, 1, 1), end=TODAY, label="2026"),
        group_by=GroupBy.CATEGORY,
        chart_hint=ChartHint.PIE,
    )
    result = ExecutionResult(total_cents=1000, transaction_count=20)
    result.rows = [GroupedRow(f"cat-{i}", 100, 2) for i in range(12)]
    assert build_chart(plan, result).kind == "bar"


def test_no_rows_means_no_chart() -> None:
    plan = AnalysisPlan(
        intent=Intent.TOTAL, date_range=DateRange(start=TODAY, end=TODAY, label="today")
    )
    assert build_chart(plan, ExecutionResult()).kind == "none"


class TestRecurringWindow:
    """Repetition cannot be observed inside a 30-day default window."""

    def test_recurring_widens_when_no_period_is_named(self, vocab: UserVocabulary) -> None:
        from ledgerai.services.analysis.planner_rules import RECURRING_DEFAULT_MONTHS

        plan, explanation = RulePlanner().plan("Which charges repeat every month?", vocab, TODAY)
        span_days = (plan.date_range.end - plan.date_range.start).days

        assert plan.intent == Intent.RECURRING
        assert span_days > 150  # roughly six months, not thirty days
        assert f"last {RECURRING_DEFAULT_MONTHS} months" in plan.date_range.label
        assert any("repetition cannot be seen" in note for note in explanation.assumptions)

    def test_an_explicit_period_is_respected(self, vocab: UserVocabulary) -> None:
        plan, _ = RulePlanner().plan("Which charges repeat every month in 2025?", vocab, TODAY)
        assert plan.date_range.label == "2025"

    def test_other_intents_keep_the_thirty_day_default(self, vocab: UserVocabulary) -> None:
        plan, _ = RulePlanner().plan("How much do I spend on coffee?", vocab, TODAY)
        assert "no period specified" in plan.date_range.label


class TestGenericWordsAreNotCategories:
    """Ordinary English words must not be read as category names."""

    def test_charges_does_not_mean_the_fees_category(self, vocab: UserVocabulary) -> None:
        plan, _ = RulePlanner().plan("Which charges repeat every month?", vocab, TODAY)
        assert plan.filters.category_slugs == []

    def test_payments_does_not_mean_the_transfers_category(
        self, vocab: UserVocabulary
    ) -> None:
        plan, _ = RulePlanner().plan("Show me my largest payments this year", vocab, TODAY)
        assert "transfers" not in plan.filters.category_slugs

    def test_an_explicit_category_name_still_matches(self, vocab: UserVocabulary) -> None:
        plan, _ = RulePlanner().plan("How much did I pay in bank fees this year?", vocab, TODAY)
        assert plan.filters.category_slugs == ["fees"]


class TestRelativeMonthWindowsAreWholeMonths:
    """"The last N months" must not end in a two-day bucket.

    Counting back from the day produces a partial month at the far edge of the
    window. Grouped by month and plotted, that partial bucket becomes a point
    near zero at the start of the line, and the narration calls it the
    lowest-spending month — arithmetically correct and a false impression.
    """

    def test_a_six_month_window_starts_on_the_first(self) -> None:
        from datetime import date as _date

        from ledgerai.services.analysis.dates import resolve_date_phrase

        window = resolve_date_phrase(
            "show me my spending trend over the last 6 months", _date(2026, 8, 27)
        )
        assert window.start == _date(2026, 3, 1)
        assert window.end == _date(2026, 8, 27)

    def test_it_covers_exactly_n_calendar_months(self) -> None:
        from datetime import date as _date

        from ledgerai.services.analysis.dates import resolve_date_phrase

        for count in (2, 3, 6, 12):
            window = resolve_date_phrase(
                f"spending over the last {count} months", _date(2026, 8, 27)
            )
            months = (window.end.year - window.start.year) * 12 + (
                window.end.month - window.start.month
            ) + 1
            assert months == count, f"{count} months resolved to {months} buckets"

    def test_it_works_across_a_year_boundary(self) -> None:
        from datetime import date as _date

        from ledgerai.services.analysis.dates import resolve_date_phrase

        window = resolve_date_phrase("the last 3 months", _date(2026, 2, 9))
        assert window.start == _date(2025, 12, 1)

    def test_day_and_week_windows_are_unchanged(self) -> None:
        """Only the month unit aligns — "the last 7 days" still means 7 days."""
        from datetime import date as _date

        from ledgerai.services.analysis.dates import resolve_date_phrase

        days = resolve_date_phrase("the last 7 days", _date(2026, 8, 27))
        assert days.start == _date(2026, 8, 21)
        assert days.end == _date(2026, 8, 27)


def test_an_unknown_name_is_called_out_not_silently_dropped(vocab: UserVocabulary) -> None:
    _, explanation = RulePlanner().plan("How much did I spend at Starbucks?", vocab, TODAY)
    assert any("starbucks" in a for a in explanation.assumptions)


def test_a_plain_total_keeps_the_generic_assumption(vocab: UserVocabulary) -> None:
    _, explanation = RulePlanner().plan("How much did I spend in total this month?", vocab, TODAY)
    assert "No category or merchant named — including all spending." in explanation.assumptions


def test_get_paid_is_an_income_question(vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan("Did I get paid this month?", vocab, TODAY)
    assert plan.direction == Direction.INCOME


def _trend_result() -> ExecutionResult:
    result = ExecutionResult(total_cents=1_210_000, transaction_count=90, metric_label="Total")
    result.rows = [
        GroupedRow("2026-06", 400_000, 30),
        GroupedRow("2026-07", 500_000, 30),
        GroupedRow("2026-08", 310_000, 30),
        GroupedRow("2026-09", 1_599, 1),
    ]
    return result


def test_a_month_in_progress_is_not_called_the_lowest() -> None:
    plan = AnalysisPlan(
        intent=Intent.TREND, group_by=GroupBy.MONTH, chart_hint=ChartHint.LINE,
        date_range=DateRange(start=date(2026, 6, 1), end=date(2026, 9, 2), label="last 4 months"),
    )
    narration = build_narration(plan, _trend_result(), {})
    assert "the lowest was 2026-08" in narration
    assert "2026-09 is still in progress, at $15.99 so far." in narration
    verified, unverified = verify_numeric_claims(narration, _trend_result())
    assert verified, unverified


def test_a_finished_last_month_is_ranked_normally() -> None:
    plan = AnalysisPlan(
        intent=Intent.TREND, group_by=GroupBy.MONTH, chart_hint=ChartHint.LINE,
        date_range=DateRange(start=date(2026, 6, 1), end=date(2026, 9, 30), label="4 months"),
    )
    narration = build_narration(plan, _trend_result(), {})
    assert "the lowest was 2026-09" in narration
    assert "in progress" not in narration


@pytest.mark.parametrize(
    "question",
    [
        "am i spending more on coffee than before?",
        "did I spend less on groceries than usual?",
        "is my dining higher this month than last month?",
    ],
)
def test_everyday_comparison_wording_gets_a_comparison(
    question: str, vocab: UserVocabulary
) -> None:
    plan, _ = RulePlanner().plan(question, vocab, TODAY)
    assert plan.intent == Intent.COMPARISON
    assert plan.compare_to is not None


def test_more_than_an_amount_is_not_a_period_comparison(vocab: UserVocabulary) -> None:
    """"more than $50" is a filter on size, already handled elsewhere; it must
    not be read as "compared with before"."""
    from ledgerai.services.analysis.dates import _MORE_THAN_BEFORE

    assert not _MORE_THAN_BEFORE.search("show charges of more than $50 at amazon")


ACCOUNTS = UserVocabulary(
    category_slugs={"dining": "Dining & Restaurants", "transfers": "Transfers & Payments"},
    merchants=["Amazon.com"],
    account_names={
        "chk": "SANDBOX — Everyday Checking",
        "card": "SANDBOX — Rewards Credit Card",
        "sav": "SANDBOX — Savings",
        "amex": "Amex Gold",
    },
    account_types={"chk": "checking", "card": "credit", "sav": "savings", "amex": "credit"},
)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("how much did I spend on my amex this year", ["amex"]),
        ("what did I spend from checking in October", ["chk"]),
        ("how much went into savings", ["sav"]),
        ("how much did I spend on my credit card last month", ["card", "amex"]),
        ("how much did I spend last month", []),
        ("what is my savings rate", []),
        ("card payments last month", []),
    ],
)
def test_questions_can_name_an_account(question: str, expected: list[str]) -> None:
    plan, explanation = RulePlanner().plan(question, ACCOUNTS, TODAY)
    assert sorted(plan.filters.account_ids) == sorted(expected)
    if expected:
        assert any(item.startswith("account: ") for item in explanation.matched_filters)


def test_an_account_and_a_category_combine() -> None:
    plan, _ = RulePlanner().plan("how much dining on my amex", ACCOUNTS, TODAY)
    assert plan.filters.account_ids == ["amex"]
    assert plan.filters.category_slugs == ["dining"]


def test_an_account_type_without_a_phrase_never_breaks_a_question() -> None:
    """The receipt holding account has type "cash". Looking that type up
    unguarded raised KeyError, so every question failed once a receipt was
    saved — this one included, though it names no account at all."""
    vocab = UserVocabulary(
        category_slugs={"dining": "Dining & Restaurants"},
        account_names={"cash": "Cash / Receipt Purchases", "amex": "Amex Gold"},
        account_types={"cash": "cash", "amex": "credit"},
    )
    plan, _ = RulePlanner().plan("how much did I spend last month", vocab, TODAY)
    assert plan.filters.account_ids == []
    plan, _ = RulePlanner().plan("how much did I spend on my amex in november", vocab, TODAY)
    assert plan.filters.account_ids == ["amex"]


def test_an_account_answer_says_which_account() -> None:
    plan = AnalysisPlan(
        intent=Intent.TOTAL,
        date_range=DateRange(
            start=date(2026, 11, 1), end=date(2026, 11, 30), label="November 2026"
        ),
        filters=Filters(account_ids=["amex"]),
    )
    result = ExecutionResult(total_cents=22265, transaction_count=6, metric_label="Total")
    narration = build_narration(plan, result, {}, {"amex": "Amex Gold"})
    assert narration.startswith("Your spending from Amex Gold during November 2026 was $222.65")


def test_the_cache_key_changes_with_the_answer_format(monkeypatch: pytest.MonkeyPatch) -> None:
    """A deploy that rewords answers must not keep serving the old wording."""
    import uuid as _uuid

    from ledgerai.services.analysis import cache

    user = _uuid.uuid4()
    before = cache.build_cache_key(user, "how much on my amex", "w1")
    monkeypatch.setattr(cache, "ANSWER_FORMAT_VERSION", "next")
    assert cache.build_cache_key(user, "how much on my amex", "w1") != before


# --- both periods named ----------------------------------------------------


@pytest.mark.parametrize(
    ("question", "period", "baseline"),
    [
        ("Did I spend more on Uber in July than June?", "July 2026", "June 2026"),
        ("How much more did I spend on Uber in July than in June?", "July 2026", "June 2026"),
        ("groceries in July vs May", "July 2026", "May 2026"),
        ("Uber in July compared to April", "July 2026", "April 2026"),
        ("Did I spend less on groceries in June than in March?", "June 2026", "March 2026"),
    ],
)
def test_a_named_baseline_is_used_as_said(
    vocab: UserVocabulary, question: str, period: str, baseline: str
) -> None:
    plan, _ = RulePlanner().plan(question, vocab, TODAY)
    assert plan.intent == Intent.COMPARISON
    assert plan.date_range.label == period
    assert plan.compare_to is not None
    assert plan.compare_to.label == baseline


def test_this_month_vs_last_month_compares_whole_last_month(vocab: UserVocabulary) -> None:
    plan, explanation = RulePlanner().plan("groceries this month vs last month", vocab, TODAY)
    assert plan.intent == Intent.COMPARISON
    assert plan.filters.category_slugs == ["groceries"]
    assert plan.compare_to is not None
    assert (plan.compare_to.start, plan.compare_to.end) == (date(2026, 7, 1), date(2026, 7, 31))
    assert any("not over yet" in a for a in explanation.assumptions)


def test_comparing_two_things_in_one_month_is_not_a_period_comparison(
    vocab: UserVocabulary,
) -> None:
    plan, _ = RulePlanner().plan("Did I spend more on dining than groceries in July?", vocab, TODAY)
    assert plan.compare_to is None


def test_change_over_the_last_months_is_a_trend(vocab: UserVocabulary) -> None:
    plan, _ = RulePlanner().plan(
        "How did my dining spending change over the last 6 months?", vocab, TODAY
    )
    assert plan.intent == Intent.TREND
    assert plan.group_by == GroupBy.MONTH
    assert plan.compare_to is None
    assert plan.filters.category_slugs == ["dining"]
