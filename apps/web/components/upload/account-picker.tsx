"use client";

import type { Account } from "@/lib/types";

export const NEW_ACCOUNT = "__new__";

export type AccountChoice =
  | { mode: "auto" }
  | { mode: "existing"; accountId: string }
  | { mode: "new"; name: string; type: "checking" | "credit" | "savings" };

const TYPE_LABEL: Record<"checking" | "credit" | "savings", string> = {
  checking: "Checking",
  credit: "Credit card",
  savings: "Savings",
};

/**
 * Which account a statement belongs to.
 *
 * Without this an Amex export landed in whichever account came first. "Work
 * it out" keeps the old behaviour for files that carry their own account
 * column; everything else is the user's call, including naming a new account.
 */
export function AccountPicker({
  accounts,
  value,
  onChange,
  disabled = false,
}: {
  accounts: Account[];
  value: AccountChoice;
  onChange: (choice: AccountChoice) => void;
  disabled?: boolean;
}) {
  const selectValue =
    value.mode === "existing"
      ? value.accountId
      : value.mode === "new"
        ? NEW_ACCOUNT
        : "";

  return (
    <fieldset
      className="mt-4 rounded-lg border border-line p-4"
      disabled={disabled}
    >
      <legend className="px-1 text-xs font-medium text-ink">
        Which account is this statement from?
      </legend>
      <div className="grid gap-3 sm:grid-cols-[1fr_auto]">
        <div>
          <label htmlFor="upload-account" className="sr-only">
            Account
          </label>
          <select
            id="upload-account"
            className="input"
            value={selectValue}
            onChange={(event) => {
              const next = event.target.value;
              if (next === "") onChange({ mode: "auto" });
              else if (next === NEW_ACCOUNT)
                onChange({ mode: "new", name: "", type: "credit" });
              else onChange({ mode: "existing", accountId: next });
            }}
          >
            <option value="">Work it out from the file</option>
            {accounts.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name} (
                {TYPE_LABEL[account.account_type as keyof typeof TYPE_LABEL] ??
                  account.account_type}
                )
              </option>
            ))}
            <option value={NEW_ACCOUNT}>+ New account…</option>
          </select>
        </div>
      </div>

      {value.mode === "new" ? (
        <div className="mt-3 grid gap-3 sm:grid-cols-[1fr_180px]">
          <div>
            <label htmlFor="new-account-name" className="label">
              Account name
            </label>
            <input
              id="new-account-name"
              className="input"
              placeholder="e.g. Amex Gold"
              maxLength={120}
              value={value.name}
              onChange={(event) =>
                onChange({ ...value, name: event.target.value })
              }
            />
          </div>
          <div>
            <label htmlFor="new-account-type" className="label">
              Type
            </label>
            <select
              id="new-account-type"
              className="input"
              value={value.type}
              onChange={(event) =>
                onChange({
                  ...value,
                  type: event.target.value as "checking" | "credit" | "savings",
                })
              }
            >
              <option value="credit">Credit card</option>
              <option value="checking">Checking</option>
              <option value="savings">Savings</option>
            </select>
          </div>
        </div>
      ) : null}

      <p className="mt-2 text-xs text-ink-muted">
        Spending is shown per account on the dashboard, and you can ask about
        one account (&ldquo;how much did I spend on my Amex?&rdquo;). Receipts
        pick their account when you review them.
      </p>
    </fieldset>
  );
}
