/** Choosing which account a statement belongs to, and seeing spend per account. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AccountBreakdown } from "@/components/dashboard/account-breakdown";
import {
  AccountPicker,
  type AccountChoice,
} from "@/components/upload/account-picker";
import type { Account } from "@/lib/types";

const accounts: Account[] = [
  {
    id: "chk",
    name: "Everyday Checking",
    institution: "X",
    account_type: "checking",
    mask: "0001",
  },
  {
    id: "card",
    name: "Rewards Card",
    institution: "X",
    account_type: "credit",
    mask: "0002",
  },
];

describe("AccountPicker", () => {
  it('starts on "work it out" and lists each account with its type', () => {
    render(
      <AccountPicker
        accounts={accounts}
        value={{ mode: "auto" }}
        onChange={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("option", { name: "Work it out from the file" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "Rewards Card (Credit card)" }),
    ).toBeInTheDocument();
  });

  it("choosing an account reports it", async () => {
    const onChange = vi.fn();
    render(
      <AccountPicker
        accounts={accounts}
        value={{ mode: "auto" }}
        onChange={onChange}
      />,
    );
    await userEvent.selectOptions(screen.getByLabelText("Account"), "card");
    expect(onChange).toHaveBeenCalledWith({
      mode: "existing",
      accountId: "card",
    });
  });

  it("a new account asks for a name and a type", async () => {
    const onChange = vi.fn();
    const value: AccountChoice = { mode: "new", name: "", type: "credit" };
    render(
      <AccountPicker accounts={accounts} value={value} onChange={onChange} />,
    );
    await userEvent.type(screen.getByLabelText("Account name"), "A");
    expect(onChange).toHaveBeenLastCalledWith({
      mode: "new",
      name: "A",
      type: "credit",
    });
    expect(screen.getByLabelText("Type")).toHaveValue("credit");
  });
});

describe("AccountBreakdown", () => {
  it("shows each account with its amount, share and a link to its transactions", () => {
    render(
      <AccountBreakdown
        periodLabel="November 2026"
        accounts={[
          {
            account_id: "card",
            name: "Rewards Card",
            account_type: "credit",
            value: 300,
            value_cents: 30000,
            transaction_count: 12,
          },
          {
            account_id: "chk",
            name: "Everyday Checking",
            account_type: "checking",
            value: 100,
            value_cents: 10000,
            transaction_count: 1,
          },
        ]}
      />,
    );
    expect(screen.getByText("$300.00")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Rewards Card/ })).toHaveAttribute(
      "href",
      "/transactions?account_id=card",
    );
  });
});
