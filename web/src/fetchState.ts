// Pure fetch state reducer and AbortController race-protection coordinator.
// Shared by api.ts (`useApi`) and imperative async effects (Freeze, RecordDialog).

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

export type ApiAction<T> =
  | { type: "idle" }
  | { type: "reset" }
  | { type: "start" }
  | { type: "success"; data: T }
  | { type: "failure"; error: string };

export function initialApiState<T>(hasPath = true): ApiState<T> {
  return { data: null, error: null, loading: hasPath };
}

export function apiReducer<T>(state: ApiState<T>, action: ApiAction<T>): ApiState<T> {
  switch (action.type) {
    case "idle":
      return { data: null, error: null, loading: false };
    case "reset":
      return { data: null, error: null, loading: true };
    case "start":
      return { data: state.data, error: null, loading: true };
    case "success":
      return { data: action.data, error: null, loading: false };
    case "failure":
      return { data: state.data, error: action.error, loading: false };
  }
}

export interface FetchSlot {
  token: number;
  signal: AbortSignal;
  isCurrent: () => boolean;
}

export interface FetchCoordinator {
  begin: () => FetchSlot;
  abortAll: () => void;
  isCurrent: (token: number, signal?: AbortSignal) => boolean;
  activeToken: () => number;
}

/** Ensures only the latest non-aborted request can commit state and aborts prior in-flight fetches. */
export function createFetchCoordinator(): FetchCoordinator {
  let seq = 0;
  let ctrl: AbortController | null = null;

  const abortAll = () => {
    seq += 1;
    if (ctrl) {
      ctrl.abort();
      ctrl = null;
    }
  };

  const isCurrent = (token: number, signal?: AbortSignal): boolean =>
    token === seq && !(signal?.aborted ?? false);

  const begin = (): FetchSlot => {
    if (ctrl) ctrl.abort();
    seq += 1;
    const token = seq;
    const nextCtrl = new AbortController();
    ctrl = nextCtrl;
    return {
      token,
      signal: nextCtrl.signal,
      isCurrent: () => isCurrent(token, nextCtrl.signal),
    };
  };

  return {
    begin,
    abortAll,
    isCurrent,
    activeToken: () => seq,
  };
}

export function isAbortError(err: unknown): boolean {
  return (
    (err instanceof Error && err.name === "AbortError")
    || (typeof DOMException !== "undefined" && err instanceof DOMException && err.name === "AbortError")
  );
}
