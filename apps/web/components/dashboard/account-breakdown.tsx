import Link from "next/link";

import { Card, CardHeader } from "@/components/ui/primitives";
import { formatCents } from "@/lib/format";
import type { AccountSlice } from "@/lib/types";

const TYPE_LABEL: Record<string, string> = {
  checking: "Checking",
  credit: "Credit card",
  savings: "Savings",
  cash: "Cash",
};

/**
 * Where the period's spending came from, account by account.
 *
 * A list with proportional bars rather than a chart: there are usually two to
 * five accounts, and each row links to that account's transactions.
 */
export function AccountBreakdown({
  accounts,
  periodLabel,
}: {
  accounts: AccountSlice[];
  periodLabel: string;
}) {
  const total = accounts.reduce((sum, item) => sum + item.value_cents, 0);
  return (
    <Card>
      <CardHeader
        title="Spending by account"
        subtitle={`${periodLabel} · transfers and card payments excluded`}
      />
      <ul className="divide-y divide-line" data-testid="account-breakdown">
        {accounts.map((item) => {
          const share = total
            ? Math.round((item.value_cents / total) * 100)
            : 0;
          return (
            <li key={item.account_id} className="px-5 py-3">
              <Link
                href={`/transactions?account_id=${item.account_id}`}
                className="flex items-baseline justify-between gap-3 hover:underline"
              >
                <span className="text-sm text-ink">
                  {item.name}
                  <span className="ml-2 text-xs text-ink-faint">
                    {TYPE_LABEL[item.account_type] ?? item.account_type} ·{" "}
                    {item.transaction_count} transaction
                    {item.transaction_count === 1 ? "" : "s"}
                  </span>
                </span>
                <span className="text-sm tabular-nums text-ink">
                  {formatCents(item.value_cents)}
                  <span className="ml-2 text-xs text-ink-faint">{share}%</span>
                </span>
              </Link>
              <div
                className="mt-2 h-1.5 rounded-full bg-surface-sunken"
                aria-hidden="true"
              >
                <div
                  className="h-1.5 rounded-full bg-brand"
                  style={{ width: `${share}%` }}
                />
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
