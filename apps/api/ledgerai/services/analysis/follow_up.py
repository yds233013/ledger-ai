"""Typed follow-up questions: "what about November?", "only on my Amex".

A follow-up is read against the plan of the answer it follows. Whatever the
follow-up names (a period, a category or merchant, an account, a new shape such
as "by merchant") replaces that part of the earlier plan; everything it does not
name is kept. Nothing else is carried over: there is no hidden conversation
state, only the previous run's validated plan, and the understanding step lists
exactly what changed and what was kept.

When the text names nothing this module recognises, or reads like a complete
new question, `merge_follow_up` returns None and the caller plans it fresh.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .dates import mentions_comparison, previous_period, resolve_date_phrase, shift_month
from .plan import AnalysisPlan, ChartHint, DateRange, Direction, Filters, GroupBy, Intent, Sort
from .planner_rules import (
    _AVERAGE,
    _BREAKDOWN,
    _COUNT,
    _INCLUDE_TRANSFERS,
    _INCOME,
    _NET,
    _RECURRING,
    _SEARCH,
    _TOP_N,
    _TREND,
    PlanExplanation,
    RulePlanner,
    UserVocabulary,
    _unrecognised_words,
)

# Openers that only make sense after an earlier answer.
_CUE = re.compile(
    r"^\s*(and|but|also|then|now|so|ok(?:ay)?|what\s+about|how\s+about|what\s+if|"
    r"only|just|same|instead|compared?|vs\.?|versus|for|on|at|in|from|by|with|without)\b"
)
# Words that point back at the earlier answer.
_POINTER = re.compile(r"\b(it|that|this|those|these|them|same|instead)\b")
_SHORT = 6

_CLEAR_SUBJECT = re.compile(
    r"\b(everything|all\s+(?:my\s+)?spending|in\s+total|overall|all\s+categories|"
    r"any\s+category|every\s+category)\b"
)
_CLEAR_ACCOUNTS = re.compile(
    r"\b(all|every|any|both)\s+(?:of\s+my\s+)?accounts?\b|\bacross\s+accounts\b"
)
_ALL_TIME = re.compile(r"\b(all\s+time|ever)\b")

# Words a follow-up uses that are not things to look up in the user's data.
_FILLER = frozenset(
    "about only just same instead then also but now okay what how if instead "
    "one ones those these them that this it again too either neither instead "
    "income earn earned earnings salary paid net cash flow saved transfers "
    "included including breakdown shown".split()
)


@dataclass(slots=True)
class FollowUpChanges:
    changed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)


def looks_like_follow_up(question: str) -> bool:
    """Short, or opens like a reply, or points back at the earlier answer."""
    text = question.lower().strip()
    words = re.findall(r"[a-z0-9']+", text)
    return len(words) <= _SHORT or bool(_CUE.search(text)) or bool(_POINTER.search(text))


def _names_period(text: str, today: date) -> DateRange | None:
    period = resolve_date_phrase(text, today)
    if "no period specified" in period.label:
        return None
    # "in total" / "overall" resolve to all time; in a follow-up they mean
    # "all categories", not "change the dates", unless the user says "ever".
    if period.label == "all available data" and not _ALL_TIME.search(text):
        return None
    return period


def _names_shape(text: str) -> bool:
    return any(
        pattern.search(text) for pattern in (_RECURRING, _TOP_N, _TREND, _BREAKDOWN, _SEARCH)
    ) or mentions_comparison(text)


def _category_names(slugs: list[str], vocab: UserVocabulary) -> str:
    return ", ".join(vocab.category_slugs.get(s, s) for s in slugs)


def _account_names(ids: list[str], vocab: UserVocabulary) -> str:
    return ", ".join(vocab.account_names.get(a, a) for a in ids)


def merge_follow_up(  # noqa: PLR0912, PLR0915 - one rule per plan part reads best flat
    previous: AnalysisPlan,
    previous_question: str,
    question: str,
    vocab: UserVocabulary,
    today: date,
) -> tuple[AnalysisPlan, PlanExplanation] | None:
    """The previous plan with only the parts this follow-up names replaced."""
    if not looks_like_follow_up(question):
        return None

    text = question.lower().strip()
    fresh, fresh_explanation = RulePlanner().plan(question, vocab, today)
    changes = FollowUpChanges()

    period = _names_period(text, today)
    shape = _names_shape(text)
    metric_named = bool(_AVERAGE.search(text) or _COUNT.search(text))
    direction_named = bool(_INCOME.search(text) or _NET.search(text))
    categories = list(fresh.filters.category_slugs)
    merchants = list(fresh.filters.merchants)
    accounts = list(fresh.filters.account_ids)
    clear_subject = bool(_CLEAR_SUBJECT.search(text))
    clear_accounts = bool(_CLEAR_ACCOUNTS.search(text))
    transfers_named = bool(_INCLUDE_TRANSFERS.search(text))

    named_anything = any(
        (period, shape, metric_named, direction_named, categories, merchants, accounts,
         clear_subject, clear_accounts, transfers_named)
    )
    if not named_anything:
        return None

    # --- subject: categories / merchants ---------------------------------
    old = previous.filters
    new_categories, new_merchants, text_query = (
        list(old.category_slugs), list(old.merchants), old.text_query
    )
    if categories or merchants:
        new_categories, new_merchants, text_query = categories, merchants, None
        named = [*(_category_names(categories, vocab).split(", ") if categories else []),
                 *merchants]
        changes.changed.append("subject → " + ", ".join(n for n in named if n))
    elif clear_subject:
        new_categories, new_merchants, text_query = [], [], None
        changes.changed.append("subject → all spending")
    else:
        kept = [*(_category_names(old.category_slugs, vocab).split(", ")
                  if old.category_slugs else []), *old.merchants]
        if kept:
            changes.kept.append("subject: " + ", ".join(k for k in kept if k))

    # --- accounts ----------------------------------------------------------
    new_accounts = list(old.account_ids)
    if accounts:
        new_accounts = accounts
        changes.changed.append("account → " + _account_names(accounts, vocab))
    elif clear_accounts:
        new_accounts = []
        changes.changed.append("account → all accounts")
    elif old.account_ids:
        changes.kept.append("account: " + _account_names(old.account_ids, vocab))

    # --- direction -----------------------------------------------------------
    direction = previous.direction
    if direction_named or ((categories or merchants) and fresh.direction != direction):
        direction = fresh.direction
        if direction != previous.direction:
            changes.changed.append(f"looking at → {direction.value}")

    exclude_transfers = (
        fresh.filters.exclude_transfers if transfers_named else old.exclude_transfers
    )
    if direction == Direction.NET:
        exclude_transfers = False

    # --- shape ---------------------------------------------------------------
    intent, group_by, chart, sort, limit, metric = (
        previous.intent, previous.group_by, previous.chart_hint,
        previous.sort, previous.limit, previous.metric,
    )
    compare_to = previous.compare_to
    if shape:
        intent, group_by, chart, sort, limit = (
            fresh.intent, fresh.group_by, fresh.chart_hint, fresh.sort, fresh.limit
        )
        changes.changed.append(f"question type → {fresh_explanation.matched_intent}")
        if fresh.intent == Intent.SEARCH and fresh.filters.text_query and not (
            categories or merchants
        ):
            text_query = fresh.filters.text_query
    if metric_named:
        metric = fresh.metric
        changes.changed.append(f"measure → {metric.value}")

    # --- period --------------------------------------------------------------
    date_range = previous.date_range
    if period is not None:
        date_range = period
        changes.changed.append(f"period → {period.label}")
    elif shape and intent == Intent.RECURRING:
        date_range = fresh.date_range  # repetition needs months of history
        if date_range != previous.date_range:
            changes.changed.append(f"period → {date_range.label}")
    elif shape and intent == Intent.TREND and previous.intent != Intent.TREND:
        end = previous.date_range.end
        date_range = DateRange(
            start=shift_month(end, -5).replace(day=1), end=end, label="the last 6 months"
        )
        changes.changed.append(f"period → {date_range.label}")
    else:
        changes.kept.append(f"period: {date_range.label}")

    # A comparison follows its period; anything else has no baseline.
    if intent == Intent.COMPARISON:
        compare_to = previous_period(date_range)
    elif shape:
        compare_to = None

    if intent == Intent.TREND and group_by not in {GroupBy.MONTH, GroupBy.WEEK}:
        group_by, chart, sort = GroupBy.MONTH, ChartHint.LINE, Sort.TIME_ASC
    if intent in {Intent.BREAKDOWN, Intent.TOP_N} and group_by is None:
        group_by = GroupBy.CATEGORY
    if intent in {Intent.TOTAL, Intent.SEARCH}:
        group_by = None

    plan = AnalysisPlan(
        intent=intent,
        direction=direction,
        currency=previous.currency,
        date_range=date_range,
        compare_to=compare_to,
        filters=Filters(
            category_slugs=new_categories,
            merchants=new_merchants,
            account_ids=new_accounts,
            text_query=text_query,
            min_amount_cents=old.min_amount_cents,
            max_amount_cents=old.max_amount_cents,
            exclude_transfers=exclude_transfers,
        ),
        group_by=group_by,
        metric=metric,
        sort=sort,
        limit=limit,
        chart_hint=chart,
    )

    assumptions = [f"Follow-up to your earlier question: “{previous_question}”."]
    if changes.changed:
        assumptions.append("Changed: " + "; ".join(changes.changed) + ".")
    if changes.kept:
        assumptions.append("Kept from before: " + "; ".join(changes.kept) + ".")
    unknown = [w for w in _unrecognised_words(text) if w not in _FILLER]
    if unknown and not (categories or merchants or accounts or clear_subject):
        assumptions.append(
            f"Didn't find “{' '.join(unknown)}” among your categories, merchants or "
            "accounts, so that part was not changed."
        )
    if plan.filters.exclude_transfers:
        assumptions.append(
            "Transfers and card payments excluded so money moved between your own "
            "accounts isn't counted as spending."
        )

    filters_described = [
        f"category: {vocab.category_slugs.get(c, c)}" for c in new_categories
    ] + [f"merchant: {m}" for m in new_merchants] + [
        f"account: {vocab.account_names.get(a, a)}" for a in new_accounts
    ]
    if text_query:
        filters_described.append(f"description contains: “{text_query}”")

    explanation = PlanExplanation(
        matched_intent=f"follow-up ({plan.intent.value})",
        matched_period=f"{date_range.label} ({date_range.start} to {date_range.end})",
        matched_filters=filters_described or ["none — all transactions in range"],
        assumptions=assumptions,
    )
    return plan, explanation


__all__ = ["looks_like_follow_up", "merge_follow_up"]
