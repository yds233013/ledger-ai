"""Deterministic question planner.

No API key, no network, no model. Given a question and the vocabulary the user
actually has (their category and merchant names), it produces a validated
AnalysisPlan. Every decision it makes is reported in the 'understanding' step
so the user can see how their words were interpreted.

This is the default planner and remains fully functional forever — the Phase 2
LLM planner is an *addition* that falls back to this one, never a replacement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .dates import (
    mentions_comparison,
    named_comparison,
    previous_period,
    resolve_date_phrase,
    shift_month,
)
from .plan import (
    AnalysisPlan,
    ChartHint,
    DateRange,
    Direction,
    Filters,
    GroupBy,
    Intent,
    Metric,
    Sort,
)

STOPWORDS = frozenset(
    """a an and the of on in for at to my me i how much did do does spend spent
    spending money show tell what which when where was were is are it that this
    last past previous next month months week weeks year years day days total
    all any some most more less than compare comparison versus vs about over
    under between during by from with please can you give list top biggest
    largest smallest highest lowest average avg mean sum count many number
    chart graph breakdown break down summary summarise summarize on
    """.split()
)

# Question-shape signals. Order matters: the first matching intent wins.
_TOP_N = re.compile(r"\b(top|biggest|largest|highest|most expensive|worst|ranked?)\b")
_TREND = re.compile(r"\b(trend|over time|each month|per month|monthly|by month|month by month|"
                    r"weekly|per week|each week|history|trajectory|"
                    r"(?:change[ds]?|changing|gone|went)\s+(?:up\s+|down\s+)?over\s+(?:the\s+)?"
                    r"(?:last|past)\s+(?:\d+|few|several|six|three|twelve)\s+months)\b")
_BREAKDOWN = re.compile(r"\b(breakdown|break down|by category|per category|by merchant|"
                        r"where.*(?:go|going)|categor|split|distribution|pie)\b")
_SEARCH = re.compile(r"\b(show|list|find|which transactions|what transactions|all my|"
                     r"search|look up|transactions? (?:for|from|at))\b")
_RECURRING = re.compile(r"\b(recurring|subscriptions?|repeat|every month|monthly charges?|"
                        r"regular(?:ly)? charge)\b")
_AVERAGE = re.compile(r"\b(average|avg|mean|typical|per transaction)\b")
_COUNT = re.compile(r"\b(how many|number of|count|times)\b")
_INCOME = re.compile(r"\b(income|earn|earned|paid me|(?:get|got|getting) paid|salary|"
                     r"paycheck|deposits?|"
                     r"money (?:in|coming in)|revenue)\b")
_NET = re.compile(r"\b(net|cash ?flow|in and out|saved|savings rate)\b")
_TOP_N_NUMBER = re.compile(r"\btop\s+(\d{1,2})\b")
_INCLUDE_TRANSFERS = re.compile(r"\b(includ\w*\s+transfers?|with\s+transfers?|"
                                r"transfers?\s+included)\b")
# Repetition needs several months of history to be visible at all.
RECURRING_DEFAULT_MONTHS = 6


@dataclass(slots=True)
class UserVocabulary:
    """What this user's data actually contains.

    Matching against the real vocabulary (rather than a fixed word list) is
    what lets "how much on Blue Bottle" resolve to a merchant filter without
    any model involved.
    """

    category_slugs: dict[str, str] = field(default_factory=dict)  # slug -> display name
    merchants: list[str] = field(default_factory=list)
    account_names: dict[str, str] = field(default_factory=dict)  # id -> name
    account_types: dict[str, str] = field(default_factory=dict)  # id -> checking|credit|savings
    # Aggregates are restricted to this; Ledger AI does not convert currencies.
    base_currency: str = "USD"


@dataclass(slots=True)
class PlanExplanation:
    """The inspectable trace shown in the 'understanding' step."""

    matched_intent: str
    matched_period: str
    matched_filters: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)


def _tokens(question: str) -> list[str]:
    words = re.findall(r"[a-z0-9']+", question.lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 2]


def _match_categories(
    question: str, vocab: UserVocabulary, claimed_by_merchant: str = ""
) -> list[str]:
    """Match category display names and a few natural synonyms.

    `claimed_by_merchant` holds the text of merchants already matched. A word
    inside a merchant name must not also trigger its category: "Blue Bottle
    Coffee" should filter to that merchant, not to the whole Dining category.
    """
    text = question.lower()
    synonyms = {
        "groceries": ("grocery", "groceries", "supermarket", "food shopping"),
        "dining": ("dining", "restaurant", "restaurants", "eating out", "takeout",
                   "take out", "coffee", "lunch", "dinner", "food delivery"),
        "transport": ("transport", "transit", "gas", "fuel", "commute", "commuting",
                      "rideshare", "uber", "parking", "car"),
        "shopping": ("shopping", "retail", "clothes", "clothing", "amazon"),
        "subscriptions": ("subscription", "subscriptions", "streaming", "memberships"),
        "utilities": ("utility", "utilities", "electric", "internet", "phone bill"),
        "housing": ("housing", "rent", "mortgage", "housing costs"),
        "health": ("health", "medical", "pharmacy", "fitness", "gym", "doctor"),
        "entertainment": ("entertainment", "movies", "games", "concerts", "fun"),
        "travel": ("travel", "flights", "hotels", "vacation", "trip", "trips"),
        "income": ("income", "salary", "paycheck", "earnings"),
        # "payments" and "charges" are ordinary English words for any
        # transaction, not names for these categories. Matching them filtered
        # "which charges repeat every month?" down to bank fees.
        "transfers": ("transfers", "card payment", "card payments"),
        "fees": ("fees", "bank fees", "bank charges", "service charge", "overdraft"),
    }
    claimed = claimed_by_merchant.lower()
    matched: list[str] = []
    for slug, display in vocab.category_slugs.items():
        needles = {display.lower(), slug.replace("-", " ")} | set(synonyms.get(slug, ()))
        hit = next(
            (n for n in needles if n and re.search(rf"\b{re.escape(n)}\b", text)), None
        )
        if hit and hit not in claimed:
            matched.append(slug)
    # A bare "food" spans two categories. Dropping it silently answered
    # "how much on food last month?" with all spending; it means groceries
    # plus eating out. "food delivery" / "food shopping" are already specific.
    if re.search(r"\bfood\b(?!\s+(?:delivery|shopping))", text) and "food" not in claimed:
        for slug in ("groceries", "dining"):
            if slug in vocab.category_slugs and slug not in matched:
                matched.append(slug)
    return matched


def _match_merchants(question: str, vocab: UserVocabulary) -> list[str]:
    """Match merchant names present in the user's own data.

    Requires a whole-word match on a token of at least 4 characters so that
    short or generic merchant names cannot swallow ordinary English.
    """
    text = question.lower()
    matched: list[str] = []
    for merchant in vocab.merchants:
        lowered = merchant.lower()
        if len(lowered) >= 4 and re.search(rf"\b{re.escape(lowered)}\b", text):
            matched.append(merchant)
            continue
        # Split on punctuation too: "Amazon.com" must answer to "amazon",
        # or the question falls through to the whole Shopping category.
        words = [w for w in re.split(r"[^a-z0-9']+", lowered) if w]
        head = words[0] if words else ""
        if len(head) >= 5 and re.search(rf"\b{re.escape(head)}\b", text):
            matched.append(merchant)
    return matched[:20]


# Words in an account's name that say nothing about which account it is.
_GENERIC_ACCOUNT_WORDS = frozenset(
    "sandbox account accounts the my bank and of card credit debit everyday rewards "
    "checking savings purchases receipt cash".split()
)
_ACCOUNT_TYPE_PHRASES = {
    "credit": re.compile(r"\b(credit\s+card|my\s+card|the\s+card|on\s+card)\b(?!\s+payments?)"),
    "checking": re.compile(r"\bchecking\b"),
    "savings": re.compile(r"\bsavings\b(?!\s+rate)"),
}


def _match_accounts(question: str, vocab: UserVocabulary) -> list[str]:
    """Accounts the question names: "my Amex card", "checking", "savings".

    A distinctive word of the account's own name ("amex", "chase") picks that
    account. Otherwise a type phrase picks every account of that type, read
    from the name, since names like "Rewards Credit Card" say what they are.
    """
    text = question.lower()
    by_name: list[str] = []
    by_type: list[str] = []
    for account_id, name in vocab.account_names.items():
        lowered = name.lower()
        words = {w for w in re.findall(r"[a-z0-9]+", lowered) if len(w) >= 3}
        distinctive = words - _GENERIC_ACCOUNT_WORDS
        if any(re.search(rf"\b{re.escape(w)}\b", text) for w in distinctive):
            by_name.append(account_id)
            continue
        kind = vocab.account_types.get(account_id) or (
            "credit" if ("credit" in words or "card" in words)
            else "savings" if "savings" in words
            else "checking" if "checking" in words
            else None
        )
        # Unknown types (the receipt holding account is "cash") have no phrase;
        # indexing blindly crashed every question once a receipt was saved.
        phrase = _ACCOUNT_TYPE_PHRASES.get(kind) if kind else None
        if phrase is not None and phrase.search(text):
            by_type.append(account_id)
    return (by_name or by_type)[:10]


def _residual_text_query(question: str, vocab: UserVocabulary, used: list[str]) -> str | None:
    """Leftover meaningful words become a description search."""
    consumed = {w for phrase in used for w in phrase.lower().split()}
    remaining = [t for t in _tokens(question) if t not in consumed]
    return " ".join(remaining[:4]) if remaining else None


# Words that only describe the period or the question's shape. Anything left
# after these and STOPWORDS is something the user named that we did not match.
_SHAPE_WORDS = frozenset(
    """today yesterday tonight weekend quarter ytd so far far ago since until
    january february march april may june july august september october november
    december jan feb mar apr jun jul aug sep sept oct nov dec cost costs pay paid
    buy bought purchase purchases transaction transactions charge charges expense
    expenses get got where does goes go have has had been per each trend trends
    category categories merchant merchants spend spends usually typical normal
    """.split()
)


def _unrecognised_words(question: str) -> list[str]:
    return [
        t for t in _tokens(question)
        if t not in _SHAPE_WORDS and not t.isdigit()
        and not re.fullmatch(r"\d+(st|nd|rd|th)?", t)
    ][:4]


class RulePlanner:
    """Deterministic planner. `name` is recorded on the run for transparency."""

    name = "rules"

    def plan(
        self,
        question: str,
        vocab: UserVocabulary,
        today: date,
    ) -> tuple[AnalysisPlan, PlanExplanation]:
        text = question.lower().strip()

        # --- period ---------------------------------------------------------
        period = resolve_date_phrase(text, today)
        wants_comparison = mentions_comparison(text)
        compare_to: DateRange | None = previous_period(period) if wants_comparison else None

        assumptions: list[str] = []

        # Both periods named ("November than October", "this month vs last
        # month"): compare exactly those, not the window before the first one.
        named = named_comparison(text, today)
        if named is not None:
            period, compare_to = named
            wants_comparison = True
            if period.end == today and (period.end - period.start) < (
                compare_to.end - compare_to.start
            ):
                assumptions.append(
                    f"{period.label[:1].upper()}{period.label[1:]} is not over yet, so it "
                    f"covers fewer days than {compare_to.label}."
                )

        # --- direction ------------------------------------------------------
        if _NET.search(text):
            direction = Direction.NET
        elif _INCOME.search(text):
            direction = Direction.INCOME
        else:
            direction = Direction.SPEND

        # --- filters --------------------------------------------------------
        # Merchants first: a merchant name may contain a category synonym, and
        # the more specific filter should win.
        merchants = _match_merchants(text, vocab)
        categories = _match_categories(text, vocab, " ".join(merchants))
        matched_filters = [f"category: {vocab.category_slugs.get(c, c)}" for c in categories]
        matched_filters += [f"merchant: {m}" for m in merchants]
        accounts = _match_accounts(text, vocab)
        matched_filters += [f"account: {vocab.account_names[a]}" for a in accounts]

        # --- intent + shape -------------------------------------------------
        metric = Metric.SUM
        if _AVERAGE.search(text):
            metric = Metric.AVG
        elif _COUNT.search(text):
            metric = Metric.COUNT

        if _RECURRING.search(text):
            intent, group_by, chart = Intent.RECURRING, GroupBy.MERCHANT, ChartHint.BAR
            matched_intent = "repeating charges"
            # A charge cannot be shown to repeat across months inside a 30-day
            # default window, so widen it when the question named no period.
            if "no period specified" in period.label:
                widened_start = shift_month(period.end, -RECURRING_DEFAULT_MONTHS)
                period = DateRange(
                    start=widened_start.replace(day=1),
                    end=period.end,
                    label=f"the last {RECURRING_DEFAULT_MONTHS} months",
                )
                assumptions.append(
                    f"No period named — looked across the last "
                    f"{RECURRING_DEFAULT_MONTHS} months, since repetition cannot be "
                    "seen in a shorter window."
                )
        elif _TOP_N.search(text):
            intent = Intent.TOP_N
            group_by = GroupBy.CATEGORY if categories or "categor" in text else GroupBy.MERCHANT
            chart = ChartHint.BAR
            matched_intent = "ranked list"
        elif _TREND.search(text):
            intent = Intent.TREND
            group_by = GroupBy.WEEK if re.search(r"\bweek", text) else GroupBy.MONTH
            chart = ChartHint.LINE
            matched_intent = "trend over time"
        elif _BREAKDOWN.search(text):
            intent = Intent.BREAKDOWN
            group_by = GroupBy.MERCHANT if "merchant" in text else GroupBy.CATEGORY
            chart = ChartHint.PIE if "pie" in text else ChartHint.BAR
            matched_intent = "breakdown"
        elif _SEARCH.search(text):
            intent, group_by, chart = Intent.SEARCH, None, ChartHint.NONE
            matched_intent = "transaction search"
        elif wants_comparison:
            intent = Intent.COMPARISON
            group_by = GroupBy.CATEGORY if not (categories or merchants) else None
            chart = ChartHint.BAR
            matched_intent = "period comparison"
        else:
            intent, group_by, chart = Intent.TOTAL, None, ChartHint.NONE
            matched_intent = "single total"

        # A trend already shows every month side by side; a second window
        # would only be a hidden extra query the answer never shows.
        if intent == Intent.TREND:
            compare_to = None

        # A comparison always needs a baseline, even if the wording was vague.
        if intent == Intent.COMPARISON and compare_to is None:
            compare_to = previous_period(period)
            assumptions.append(f"Compared against {compare_to.label}.")

        # A bare total is more useful with its previous period beside it.
        if intent == Intent.TOTAL and compare_to is not None:
            intent = Intent.COMPARISON
            matched_intent = "period comparison"

        # A free-text description filter only makes sense for a search. Deriving
        # one for a trend or breakdown would silently filter the aggregate down
        # to rows whose description happens to contain a word from the question.
        text_query = None
        if intent == Intent.SEARCH and not categories and not merchants:
            text_query = _residual_text_query(text, vocab, [])
            if text_query:
                matched_filters.append(f"description contains: “{text_query}”")

        filters = Filters(
            category_slugs=categories,
            merchants=merchants,
            account_ids=accounts,
            text_query=text_query,
            exclude_transfers=(
                not _INCLUDE_TRANSFERS.search(text) and direction != Direction.NET
            ),
        )

        limit = 25
        if match := _TOP_N_NUMBER.search(text):
            limit = max(1, min(100, int(match.group(1))))
        elif intent == Intent.TOP_N:
            limit = 10
            assumptions.append("Showing the top 10 by default.")
        elif intent == Intent.SEARCH:
            limit = 50

        if not categories and not merchants and not text_query and not accounts:
            unknown = _unrecognised_words(text)
            if unknown:
                # Say so plainly: "Starbucks" with no Starbucks rows must not
                # read as if the total below were Starbucks spending.
                assumptions.append(
                    f"Didn't find “{' '.join(unknown)}” among your categories or "
                    "merchants — including all spending."
                )
            else:
                assumptions.append("No category or merchant named — including all spending.")
        if filters.exclude_transfers:
            assumptions.append(
                "Transfers and card payments excluded so money moved between your own "
                "accounts isn't counted as spending."
            )
        if "no period specified" in period.label:
            assumptions.append("No time period named — defaulted to the last 30 days.")

        plan = AnalysisPlan(
            intent=intent,
            direction=direction,
            currency=vocab.base_currency,
            date_range=period,
            compare_to=compare_to,
            filters=filters,
            group_by=group_by,
            metric=metric,
            sort=Sort.TIME_ASC if intent == Intent.TREND else Sort.VALUE_DESC,
            limit=limit,
            chart_hint=chart,
        )
        explanation = PlanExplanation(
            matched_intent=matched_intent,
            matched_period=f"{period.label} ({period.start} to {period.end})",
            matched_filters=matched_filters or ["none — all transactions in range"],
            assumptions=assumptions,
        )
        return plan, explanation
