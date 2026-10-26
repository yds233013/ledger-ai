# Screens

All figures are synthetic.

## Dashboard

![Dashboard showing spending, a category breakdown and an eight-month trend](images/dashboard.jpg)

Spend for the period, month-over-month change, category breakdown and a trend.
Transfers and card payments are excluded so money moved between your own accounts
is not counted as spending, and the exclusion is stated rather than assumed. The
trend covers as many months as the account actually has — plotting absent history
as `$0` would read as "you spent nothing", not "there is no data here".

## Alerts

![Alerts grouped by severity, each with an expandable explanation](images/alerts.jpg)

Three bands, ordered by how much attention each deserves:

| Band | Contains | Framing |
|---|---|---|
| **Worth reviewing** | exact and near duplicates | the only class suggesting an action — you may have been charged twice |
| **Unusual for you** | unusual amounts, large-for-merchant charges | larger than your own history suggests, often perfectly normal |
| **For information** | first-time merchants | noted in passing, nothing to act on |

Every alert opens to show the statistics that produced it. None is a fraud claim,
and the panel says so.

## Transactions

![Transactions filtered to those carrying an open alert](images/transactions-flagged.jpg)

Search, filter, and inline correction with optimistic updates that roll back
precisely on failure. Filter state lives in the **URL**, which is what makes the
dashboard's *"View all flagged transactions"* an ordinary link — and what makes a
filtered view shareable and the back button work.

Note that `21 flagged` and `5 need review` are different counts: an alerted
charge is usually categorized with full confidence and is not in the review
queue at all.

## Upload

![CSV upload progressing through six pipeline stages](images/upload-processing.jpg)

Drag-and-drop CSV or receipt, with live progress through
`queued → extracting → normalizing → categorizing → analyzing → complete`.
Re-uploading identical bytes reports *"This exact file was already processed"*
and creates zero duplicate transactions.

## Receipt review

![Receipt image beside extracted fields with per-field confidence](images/receipt-review.jpg)

JPEG, PNG and PDF read locally with Tesseract. The original sits beside the
extracted fields, each with its own confidence — note `TIP` reading **not found**
where OCR could not recover it. Nothing is asserted that was not read.

A receipt is **inert until confirmed**: it holds values but owns no transaction,
because turning a photo into spending is the user's decision, not OCR's. On
confirmation it either links to a matching imported transaction or creates a new
one in a clearly-labelled `Cash / Receipt Purchases` account — never silently
attached to a bank account.

## Ask Ledger

![Ask Ledger showing five analysis steps, the total, caveats and a chart](images/ask-ledger.jpg)

Every step is timed and expandable. The caveats are part of the answer, not a
footnote: transfers excluded, and a EUR transaction named as excluded because
Ledger AI does not convert currencies.

## Settings and data controls

![Deletion preview listing exactly what will be removed and what will be kept](images/deletion-preview.jpg)

Export everything as a ZIP; delete your data while keeping your sign-in; or
delete the account outright. The preview counts **the same tables the delete
iterates**, and says what will be *kept* as well as what will go.

