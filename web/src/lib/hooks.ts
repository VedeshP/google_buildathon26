import { useCallback, useEffect, useRef, useState } from "react";
import { API, type RunEvent } from "./api";

/** Load data once, reload on demand; keeps the last good value while reloading. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setData(await fnRef.current());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload, setData };
}

/**
 * Subscribe to Saakshi's server-sent events: one run (`/runs/{id}/stream`) or every run (`/stream`).
 * Calls `onEvent` for each event; the subscription is closed on unmount.
 */
export function useEventStream(runId: string | null | "*", onEvent: (ev: RunEvent) => void) {
  const handler = useRef(onEvent);
  handler.current = onEvent;
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!runId) return;
    const url = runId === "*" ? `${API}/stream` : `${API}/runs/${runId}/stream`;
    const es = new EventSource(url);
    const types = ["run_created", "run_updated", "input", "tool_call", "guard", "outcome", "dispute",
                   "witness", "witness_started", "agent_text", "user_msg"];
    const listener = (e: MessageEvent) => {
      try {
        handler.current(JSON.parse(e.data) as RunEvent);
      } catch {
        /* ignore malformed */
      }
    };
    types.forEach((t) => es.addEventListener(t, listener));
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    return () => {
      types.forEach((t) => es.removeEventListener(t, listener));
      es.close();
      setConnected(false);
    };
  }, [runId]);

  return connected;
}

/** Re-run a callback at most once per `ms` while events keep arriving. */
export function useThrottled(fn: () => void, ms = 400) {
  const timer = useRef<number | null>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  useEffect(() => () => {
    if (timer.current) window.clearTimeout(timer.current);
  }, []);
  return useCallback(() => {
    if (timer.current) return;
    timer.current = window.setTimeout(() => {
      timer.current = null;
      fnRef.current();
    }, ms);
  }, [ms]);
}
