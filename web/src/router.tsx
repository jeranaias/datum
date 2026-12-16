// A tiny router: real History-API paths (/requirements/R1) under `datum serve`,
// and hash routes (#/requirements/R1) in static read-only demo mode (`--mode demo`).
import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";
import { DEMO_MODE } from "./api";
import { normalizeRoute, toDemoHref } from "./graphLogic";

function safeOrigin(): string {
  try {
    if (typeof location !== "undefined" && location.origin && location.origin !== "null") {
      return location.origin;
    }
  } catch { /* ignore */ }
  return "http://localhost";
}

function currentRoute(): string {
  if (DEMO_MODE) {
    const raw = location.hash.replace(/^#/, "");
    return normalizeRoute(raw || "/readiness");
  }
  return location.pathname + location.search;
}

export function navigate(to: string, replace = false) {
  const target = normalizeRoute(to);
  if (DEMO_MODE) {
    const nextHash = toDemoHref(target);
    if (location.hash === nextHash) return;
    if (replace) history.replaceState(null, "", location.pathname + location.search + nextHash);
    else location.hash = nextHash;
    window.dispatchEvent(new Event("datum:navigate"));
    if (!replace) document.querySelector(".main")?.scrollTo({ top: 0 });
    return;
  }
  if (target === location.pathname + location.search) return;
  if (replace) history.replaceState(null, "", target); else history.pushState(null, "", target);
  window.dispatchEvent(new Event("datum:navigate"));
  if (!replace) document.querySelector(".main")?.scrollTo({ top: 0 });
}

export function useLocation(): { path: string; query: URLSearchParams } {
  const [loc, setLoc] = useState(currentRoute);
  useEffect(() => {
    const on = () => {
      const next = currentRoute();
      setLoc((prev) => (prev === next ? prev : next));
    };
    window.addEventListener("popstate", on);
    window.addEventListener("hashchange", on);
    window.addEventListener("datum:navigate", on);
    return () => {
      window.removeEventListener("popstate", on);
      window.removeEventListener("hashchange", on);
      window.removeEventListener("datum:navigate", on);
    };
  }, []);
  try {
    const u = new URL(loc, safeOrigin());
    return { path: u.pathname.replace(/\/+$/, "") || "/", query: u.searchParams };
  } catch {
    return { path: "/", query: new URLSearchParams() };
  }
}

export function setQueryParams(updates: Record<string, string | null>, replace = true) {
  try {
    const u = new URL(currentRoute(), safeOrigin());
    for (const [key, value] of Object.entries(updates)) {
      if (value === null || value === "") u.searchParams.delete(key);
      else u.searchParams.set(key, value);
    }
    navigate(u.pathname + u.search, replace);
  } catch {
    navigate("/", replace);
  }
}

export function setQuery(key: string, value: string | null) {
  setQueryParams({ [key]: value }, true);
}

type LinkProps = AnchorHTMLAttributes<HTMLAnchorElement> & { to: string };

export function Link({ to, onClick, children, ...rest }: LinkProps) {
  const target = normalizeRoute(to);
  if (import.meta.env.DEV && to.includes("#")) {
    console.warn(`Link \`to\` should encode literal '#' with enc() to avoid hash truncation: ${to}`);
  }
  const go = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(target);
  };
  const href = DEMO_MODE ? toDemoHref(target) : target;
  return <a href={href} onClick={go} {...rest}>{children}</a>;
}

export const enc = encodeURIComponent;
