// Fetch wrapper for the Datum API. Every request carries X-Datum-Actor, built from the Name box
// (local mode: the person acting) or an explicit agent label for testing.
import { useCallback, useEffect, useRef, useState } from "react";

export const BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? "/api";

let actorHeader = "person:engineer";
export function setActor(label: string) { actorHeader = label; }
export function currentActor(): string { return actorHeader; }

export class ApiError extends Error {
  status: number;
  humanOnly: boolean;
  constructor(status: number, detail: string, humanOnly = false) {
    super(detail);
    this.status = status;
    this.humanOnly = humanOnly;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers = new Headers({ "X-Datum-Actor": actorHeader });
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const r = await fetch(BASE + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!r.ok) {
    let detail = `${r.status} ${r.statusText}`;
    let human = false;
    try { const j = await r.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); human = !!j.human_only; } catch { /* not JSON */ }
    throw new ApiError(r.status, detail, human);
  }
  return (await r.json()) as T;
}

export const get = <T,>(path: string) => request<T>("GET", path);
export const post = <T,>(path: string, body: unknown = {}) => request<T>("POST", path, body);

/** Tell every mounted page to reload its data (after any change). */
export function changed() { window.dispatchEvent(new Event("datum:changed")); }

export interface Loaded<T> { data: T | null; error: string | null; loading: boolean; reload: () => void }

/** GET `path`, keep the last data while reloading, refetch on `datum:changed`. */
export function useApi<T>(path: string | null): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const seq = useRef(0);
  const load = useCallback(() => {
    if (!path) return;
    const n = ++seq.current;
    setLoading(true);
    get<T>(path).then(
      (d) => { if (n === seq.current) { setData(d); setError(null); setLoading(false); } },
      (e: Error) => { if (n === seq.current) { setError(e.message); setLoading(false); } },
    );
  }, [path]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => {
    window.addEventListener("datum:changed", load);
    return () => window.removeEventListener("datum:changed", load);
  }, [load]);
  return { data, error, loading, reload: load };
}
