import type { AnalysisResult } from '@/lib/types';

/** One earlier question and its answer, shown above the current answer. */
export interface ThreadTurn {
  runId: string;
  question: string;
  narration: string;
}

export const MAX_THREAD_TURNS = 10;

/**
 * The conversation so far, given the answer on screen and whether the next
 * question continues it (a typed follow-up or a refinement chip).
 *
 * A new, unrelated question starts an empty thread; a follow-up moves the
 * current answer into the thread.
 */
export function nextThread(
  thread: ThreadTurn[],
  current: AnalysisResult | null,
  question: string,
  continues: boolean,
): ThreadTurn[] {
  if (!continues) return [];
  // Retrying a follow-up that failed: nothing new to add, keep the thread.
  if (!current) return thread;
  const turn: ThreadTurn = {
    runId: current.run_id,
    question: current.question ?? question,
    narration: current.narration,
  };
  return [...thread, turn].slice(-MAX_THREAD_TURNS);
}

/** The run a typed question should be read against, if any. */
export function followUpTarget(result: AnalysisResult | null): string | undefined {
  if (!result || result.declined || !result.plan) return undefined;
  return result.run_id;
}
