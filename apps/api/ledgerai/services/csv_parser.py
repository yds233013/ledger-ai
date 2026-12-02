"""Bank-statement CSV parsing.

Real statements differ per institution, so the parser maps *logical* fields
(date / description / amount) onto whatever headers the file actually uses,
and tolerates the two common amount layouts:

  * one signed "Amount" column
  * separate "Debit" and "Credit" columns

Rows that cannot be parsed are collected as errors rather than aborting the
import — a single malformed row should not cost the user the other 400.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date

from ..security.validators import ValidationError, decode_csv, normalize_header
from .normalize import extract_merchant, normalize_description, parse_amount_to_cents, parse_date

DATE_ALIASES = (
    "date", "posteddate", "transactiondate", "postingdate", "posted", "transdate", "postdate",
)
# "details" is the debit/credit flag in Chase checking exports and "memo" is
# boilerplate in U.S. Bank's, so a real description column wins over both.
DESC_ALIASES = ("description", "narrative", "payee", "name", "details", "memo")
AMOUNT_ALIASES = ("amount", "value", "amountusd")
DEBIT_ALIASES = ("debit", "withdrawal", "withdrawals", "moneyout")
CREDIT_ALIASES = ("credit", "deposit", "deposits", "moneyin")
ACCOUNT_ALIASES = ("account", "accountname", "accountnumber", "card")

# How far down to look for the real header. Bank of America, for one, puts a
# balance summary above it.
HEADER_SEARCH_ROWS = 30

# Card issuers that export purchases as positive numbers (American Express
# writes the card member on every row).
_CARD_EXPORT_HEADERS = {"cardmember", "extendeddetails", "appearsonyourstatementas"}
_PAYMENT_WORDS = re.compile(r"\b(payment|thank you|autopay|auto-pay)\b", re.IGNORECASE)
_BALANCE_ROW = re.compile(r"^\s*(beginning|ending|opening|closing) balance\b", re.IGNORECASE)


@dataclass(slots=True)
class Layout:
    """Where the fields are in this file, found by reading it, not by bank name."""

    dialect: type[csv.Dialect] | csv.Dialect
    header_row: int | None              # None: the file has no header row
    date: int
    description: int
    amount: int | None = None
    debit: int | None = None
    credit: int | None = None
    account: int | None = None
    names: dict[str, str] = field(default_factory=dict)
    card_export: bool = False


def _sniff(text: str) -> type[csv.Dialect] | csv.Dialect:
    try:
        return csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        return csv.excel


def _index(normalized: list[str], aliases: tuple[str, ...]) -> int | None:
    return next((normalized.index(a) for a in aliases if a in normalized), None)


def _layout_from_header(rows: list[list[str]], dialect) -> Layout | None:  # noqa: ANN001
    for row_number, row in enumerate(rows[:HEADER_SEARCH_ROWS]):
        normalized = [normalize_header(cell) for cell in row]
        date_i = _index(normalized, DATE_ALIASES)
        desc_i = _index(normalized, DESC_ALIASES)
        amount_i = _index(normalized, AMOUNT_ALIASES)
        debit_i = _index(normalized, DEBIT_ALIASES)
        credit_i = _index(normalized, CREDIT_ALIASES)
        if date_i is None or desc_i is None or (amount_i is None and debit_i is None
                                                and credit_i is None):
            continue
        names = {"date": row[date_i], "description": row[desc_i]}
        names["amount"] = (
            row[amount_i] if amount_i is not None
            else f"{row[debit_i] if debit_i is not None else ''}/"
                 f"{row[credit_i] if credit_i is not None else ''}"
        )
        account_i = _index(normalized, ACCOUNT_ALIASES)
        if account_i is not None:
            names["account"] = row[account_i]
        return Layout(
            dialect=dialect, header_row=row_number, date=date_i, description=desc_i,
            amount=amount_i, debit=debit_i, credit=credit_i, account=account_i, names=names,
            card_export=amount_i is not None and bool(_CARD_EXPORT_HEADERS & set(normalized)),
        )
    return None


def _parses(parser, value: str) -> bool:  # noqa: ANN001
    try:
        parser(value)
    except (ValueError, TypeError, ArithmeticError):
        return False
    return True


def _layout_without_header(rows: list[list[str]], dialect) -> Layout | None:  # noqa: ANN001
    """Wells Fargo-style files: no header, so read the columns' contents."""
    sample = [row for row in rows[:20] if any(cell.strip() for cell in row)]
    if not sample:
        return None
    width = max(len(row) for row in sample)

    def share(column: int, test) -> float:  # noqa: ANN001
        cells = [row[column].strip() for row in sample if column < len(row)]
        return sum(1 for cell in cells if cell and test(cell)) / len(sample)

    def is_date(cell: str) -> bool:
        return _parses(parse_date, cell)

    def is_money(cell: str) -> bool:
        return any(ch.isdigit() for ch in cell) and not is_date(cell) and _parses(
            parse_amount_to_cents, cell
        )

    date_i = next((c for c in range(width) if share(c, is_date) >= 0.8), None)
    amount_i = next(
        (c for c in range(width) if c != date_i and share(c, is_money) >= 0.8), None
    )
    text_columns = [
        c for c in range(width)
        if c not in (date_i, amount_i) and share(c, lambda v: any(ch.isalpha() for ch in v)) >= 0.8
    ]
    if date_i is None or amount_i is None or not text_columns:
        return None
    desc_i = max(
        text_columns,
        key=lambda c: sum(len(row[c]) for row in sample if c < len(row)),
    )
    return Layout(
        dialect=dialect, header_row=None, date=date_i, description=desc_i, amount=amount_i,
        names={"date": f"column {date_i + 1}", "description": f"column {desc_i + 1}",
               "amount": f"column {amount_i + 1}"},
    )


def detect_layout(text: str) -> Layout:
    """Find the header (anywhere in the first rows) or infer a headerless layout.

    Raises ValidationError, with a message the UI shows verbatim, when neither works.
    """
    dialect = _sniff(text)
    rows = list(csv.reader(io.StringIO(text), dialect))
    layout = _layout_from_header(rows, dialect) or _layout_without_header(rows, dialect)
    if layout is None:
        raise ValidationError(
            "Couldn't find the date, description and amount in this CSV. Expected a "
            "header row naming them (anywhere in the first rows), or a file whose "
            "columns are plainly dates, amounts and descriptions."
        )
    return layout


@dataclass(slots=True)
class ParsedRow:
    row_index: int
    posted_date: date
    amount_cents: int
    raw_description: str
    normalized_description: str
    merchant: str
    account_hint: str | None = None


@dataclass(slots=True)
class RowError:
    row_index: int
    message: str
    raw: str


@dataclass(slots=True)
class ParseResult:
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    header_mapping: dict[str, str] = field(default_factory=dict)

    @property
    def total_rows(self) -> int:
        return len(self.rows) + len(self.errors)


def _find(normalized: dict[str, str], aliases: tuple[str, ...]) -> str | None:
    return next((normalized[a] for a in aliases if a in normalized), None)


def parse_statement_csv(data: bytes) -> ParseResult:
    """Parse raw CSV bytes into normalized rows.

    Raises ValidationError only for file-level problems (no usable date,
    description and amount). Row-level problems become RowErrors.
    """
    text = decode_csv(data)
    if not text.strip():
        raise ValidationError("CSV is empty")

    layout = detect_layout(text)
    mapping = dict(layout.names)
    result = ParseResult(header_mapping=mapping)
    all_rows = list(csv.reader(io.StringIO(text), layout.dialect))
    body = all_rows[(layout.header_row + 1) if layout.header_row is not None else 0:]

    def cell(row: list[str], index: int | None) -> str:
        return row[index].strip() if index is not None and index < len(row) else ""

    # Row numbers match what csv.DictReader used to produce (blank lines are
    # not counted), because the dedupe hash includes them: re-uploading a file
    # imported before this parser must still be recognized as the same rows.
    index = -1
    for row in body:
        if not row:
            continue
        index += 1
        description = cell(row, layout.description)
        if _BALANCE_ROW.match(description) and not cell(row, layout.amount):
            continue  # a statement's opening/closing balance line, not a transaction
        raw_repr = ",".join(value for value in row if value)[:200]
        try:
            posted = parse_date(cell(row, layout.date))
            if not description:
                raise ValueError("Description is blank")
            cents = _resolve_amount(
                cell(row, layout.amount), cell(row, layout.debit), cell(row, layout.credit)
            )
            if cents == 0:
                raise ValueError("Amount is zero")
            result.rows.append(
                ParsedRow(
                    row_index=index,
                    posted_date=posted,
                    amount_cents=cents,
                    raw_description=description[:512],
                    normalized_description=normalize_description(description)[:512],
                    merchant=extract_merchant(description),
                    account_hint=cell(row, layout.account) or None,
                )
            )
        except (ValueError, TypeError, ArithmeticError) as exc:
            result.errors.append(RowError(row_index=index, message=str(exc), raw=raw_repr))

    if not result.rows:
        detail = f" First error: {result.errors[0].message}" if result.errors else ""
        raise ValidationError(f"No valid transaction rows could be parsed from this CSV.{detail}")

    if layout.amount is not None and _charges_are_positive(layout, result.rows):
        # This app's convention is negative = money out. Card exports that
        # write purchases as positive numbers are flipped, and the mapping
        # records it so the upload says what was done.
        for parsed in result.rows:
            parsed.amount_cents = -parsed.amount_cents
        mapping["sign"] = (
            "purchases were positive in this file (card export), so signs were flipped"
        )

    return result


def _charges_are_positive(layout: Layout, rows: list[ParsedRow]) -> bool:
    """True for card exports that list purchases as positive amounts.

    Known card headers decide it outright. Otherwise it takes both signals: most
    rows positive, and the negative rows read like card payments. A savings
    account (mostly deposits) has no "payment - thank you" rows, so it is left as is.
    """
    if layout.card_export:
        return True
    positives = sum(1 for row in rows if row.amount_cents > 0)
    negatives = [row for row in rows if row.amount_cents < 0]
    return (
        len(rows) >= 3
        and positives / len(rows) >= 0.75
        and any(_PAYMENT_WORDS.search(row.raw_description) for row in negatives)
    )


def _resolve_amount(amount: str, debit: str, credit: str) -> int:
    """Single signed column, or a debit/credit pair.

    In the debit/credit layout, debits are written as positive numbers and mean
    money out, so they are negated to match our sign convention.
    """
    if amount:
        return parse_amount_to_cents(amount)
    if debit:
        return -abs(parse_amount_to_cents(debit))
    if credit:
        return abs(parse_amount_to_cents(credit))
    raise ValueError("No amount found in amount/debit/credit columns")
