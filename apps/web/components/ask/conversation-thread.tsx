'use client';

import { Card } from '@/components/ui/primitives';

import type { ThreadTurn } from './thread';

/**
 * The questions asked so far in this conversation, oldest first, ending with
 * the one being answered below. Earlier answers are shown as their one-line
 * explanation; the full working of the latest answer is underneath.
 */
export function ConversationThread({
  turns,
  current,
}: {
  turns: ThreadTurn[];
  current: string;
}) {
  return (
    <Card className="p-4">
      <h2 className="mb-3 text-xs font-medium uppercase tracking-wide text-ink-muted">
        {turns.length ? 'This conversation' : 'Your question'}
      </h2>
      <ol className="space-y-3">
        {turns.map((turn) => (
          <li key={turn.runId} className="space-y-1">
            <p className="text-sm font-medium text-ink">
              <span className="sr-only">You asked: </span>
              {turn.question}
            </p>
            <p className="border-l-2 border-line pl-3 text-xs leading-relaxed text-ink-muted">
              {turn.narration}
            </p>
          </li>
        ))}
        <li aria-current="step">
          <p className="text-sm font-medium text-brand">
            <span className="sr-only">Now answering: </span>
            {current}
          </p>
        </li>
      </ol>
    </Card>
  );
}
