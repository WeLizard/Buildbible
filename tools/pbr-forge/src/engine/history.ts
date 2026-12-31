export interface HistoryRecord<T> {
  past: T[];
  present: T;
  future: T[];
  maxDepth: number;
}

export function createHistory<T>(initial: T, maxDepth = 50): HistoryRecord<T> {
  return {
    past: [],
    present: initial,
    future: [],
    maxDepth: Math.max(2, maxDepth),
  };
}

export function pushHistory<T>(history: HistoryRecord<T>, next: T): HistoryRecord<T> {
  const past = [...history.past, history.present];
  if (past.length > history.maxDepth) {
    past.splice(0, past.length - history.maxDepth);
  }
  return {
    past,
    present: next,
    future: [],
    maxDepth: history.maxDepth,
  };
}

export function replacePresentHistory<T>(history: HistoryRecord<T>, next: T): HistoryRecord<T> {
  return {
    ...history,
    present: next,
  };
}

export function canUndo<T>(history: HistoryRecord<T>): boolean {
  return history.past.length > 0;
}

export function canRedo<T>(history: HistoryRecord<T>): boolean {
  return history.future.length > 0;
}

export function undoHistory<T>(history: HistoryRecord<T>): HistoryRecord<T> {
  if (history.past.length === 0) return history;
  const previous = history.past[history.past.length - 1];
  const newPast = history.past.slice(0, -1);
  return {
    past: newPast,
    present: previous,
    future: [history.present, ...history.future],
    maxDepth: history.maxDepth,
  };
}

export function redoHistory<T>(history: HistoryRecord<T>): HistoryRecord<T> {
  if (history.future.length === 0) return history;
  const next = history.future[0];
  const newFuture = history.future.slice(1);
  return {
    past: [...history.past, history.present],
    present: next,
    future: newFuture,
    maxDepth: history.maxDepth,
  };
}
