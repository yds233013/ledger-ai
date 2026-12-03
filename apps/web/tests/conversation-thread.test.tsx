import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ConversationThread } from '@/components/ask/conversation-thread';
import { MAX_THREAD_TURNS, followUpTarget, nextThread, type ThreadTurn } from '@/components/ask/thread';
import type { AnalysisResult } from '@/lib/types';

function answer(overrides: Partial<AnalysisResult> = {}): AnalysisResult {
  return {
    run_id: 'run-1',
    question: 'How much on groceries in October?',
    plan: { intent: 'total' },
    result: null,
    chart: null,
    narration: 'You spent $412.30 on Groceries in October 2026.',
    supporting_transactions: [],
    cached: false,
    declined: false,
    ...overrides,
  };
}

describe('nextThread', () => {
  it('starts empty for a new question', () => {
    const earlier: ThreadTurn[] = [{ runId: 'a', question: 'q', narration: 'n' }];
    expect(nextThread(earlier, answer(), 'q', false)).toEqual([]);
  });

  it('moves the answer on screen into the thread for a follow-up', () => {
    const thread = nextThread([], answer(), 'ignored', true);
    expect(thread).toEqual([
      {
        runId: 'run-1',
        question: 'How much on groceries in October?',
        narration: 'You spent $412.30 on Groceries in October 2026.',
      },
    ]);
  });

  it('keeps the thread when retrying a follow-up that failed', () => {
    const earlier: ThreadTurn[] = [{ runId: 'a', question: 'q', narration: 'n' }];
    expect(nextThread(earlier, null, 'q', true)).toEqual(earlier);
  });

  it('keeps only the most recent turns', () => {
    let thread: ThreadTurn[] = [];
    for (let i = 0; i < MAX_THREAD_TURNS + 3; i += 1) {
      thread = nextThread(thread, answer({ run_id: `run-${i}` }), 'q', true);
    }
    expect(thread).toHaveLength(MAX_THREAD_TURNS);
    expect(thread.at(-1)?.runId).toBe(`run-${MAX_THREAD_TURNS + 2}`);
  });
});

describe('followUpTarget', () => {
  it('follows up on a normal answer', () => {
    expect(followUpTarget(answer())).toBe('run-1');
  });

  it('does not follow up on a declined advice question or nothing', () => {
    expect(followUpTarget(answer({ declined: true }))).toBeUndefined();
    expect(followUpTarget(answer({ plan: null }))).toBeUndefined();
    expect(followUpTarget(null)).toBeUndefined();
  });
});

describe('ConversationThread', () => {
  it('lists earlier questions with their answers, then the current one', () => {
    render(
      <ConversationThread
        turns={[{ runId: 'a', question: 'Groceries in October?', narration: 'You spent $412.30.' }]}
        current="what about November?"
      />,
    );
    expect(screen.getByText('This conversation')).toBeInTheDocument();
    expect(screen.getByText('Groceries in October?')).toBeInTheDocument();
    expect(screen.getByText('You spent $412.30.')).toBeInTheDocument();
    expect(screen.getByText('what about November?')).toBeInTheDocument();
  });

  it('shows just the question when there is no history', () => {
    render(<ConversationThread turns={[]} current="Groceries in October?" />);
    expect(screen.getByText('Your question')).toBeInTheDocument();
  });
});
