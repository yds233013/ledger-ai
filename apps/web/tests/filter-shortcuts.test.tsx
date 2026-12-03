/**
 * The "N need review" and "N flagged" badges count every transaction, so a
 * click must show every one of them, whatever was being searched before.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import { TransactionFilters } from '@/components/transactions/filters';
import type { Facets } from '@/lib/types';

const facets: Facets = {
  categories: [],
  accounts: [],
  merchants: [],
  review_count: 3,
  flagged_count: 22,
  total_count: 225,
};

describe('shortcut badges', () => {
  it('need review clears an earlier search so all three show', async () => {
    const onChange = vi.fn();
    render(
      <TransactionFilters
        query={{ search: 'Amazon.com' }}
        facets={facets}
        onChange={onChange}
        onReset={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /3 need review/ }));
    const patch = onChange.mock.calls[0][0];
    expect(patch.review).toBe('needs_review');
    expect(patch).toHaveProperty('search', undefined);
  });

  it('flagged clears other filters too', async () => {
    const onChange = vi.fn();
    render(
      <TransactionFilters
        query={{ category_slug: 'groceries' }}
        facets={facets}
        onChange={onChange}
        onReset={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /22 flagged/ }));
    const patch = onChange.mock.calls[0][0];
    expect(patch.flagged).toBe(true);
    expect(patch).toHaveProperty('category_slug', undefined);
  });

  it('clicking an active badge only turns that badge off', async () => {
    const onChange = vi.fn();
    render(
      <TransactionFilters
        query={{ review: 'needs_review' }}
        facets={facets}
        onChange={onChange}
        onReset={vi.fn()}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: /3 need review/ }));
    expect(onChange).toHaveBeenCalledWith({ review: undefined });
  });
});
