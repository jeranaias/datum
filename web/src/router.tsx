// A tiny router: real History-API paths (/requirements/R1) under `datum serve`,
// and hash routes (#/requirements/R1) in static read-only demo mode (`--mode demo`).
import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";
import { DEMO_MODE } from "./api";

function currentRoute(): string {
  if (DEMO_MODE) {
    const raw = location.hash.replace(/^#/, "");
    return raw.startsWith("/") ? raw : raw ? `/${raw}` : "/readiness";
  }
  return location.pathname + location.search;
}

export function navigate(to: string, replace = false) {
  const target = to.startsWith("/") ? to : `/${to}`;
  if (DEMO_MODE) {
    const nextHash = `#${target}`;
    if (location.hash === nextHash) return;
    if (replace) history.replaceState(null, "", location.pathname + location.search + nextHash);
    else location.hash = target;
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
    const on = () => setLoc(currentRoute());
    window.addEventListener("popstate", on);
    window.addEventListener("hashchange", on);
    window.addEventListener("datum:navigate", on);
    return () => {
      window.removeEventListener("popstate", on);
      window.removeEventListener("hashchange", on);
      window.removeEventListener("datum:navigate", on);
    };
  }, []);
  const u = new URL(loc, location.origin);
  return { path: u.pathname.replace(/\/+$/, "") || "/", query: u.searchParams };
}

export function setQuery(key: string, value: string | null) {
  const u = new URL(currentRoute(), location.origin);
  if (value === null || value === "") u.searchParams.delete(key); else u.searchParams.set(key, value);
  navigate(u.pathname + u.search, true);
}

type LinkProps = AnchorHTMLAttributes<HTMLAnchorElement> & { to: string };

export function Link({ to, onClick, children, ...rest }: LinkProps) {
  const go = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    navigate(to);
  };
  const href = DEMO_MODE ? `#${to.startsWith("/") ? to : `/${to}`}` : to;
  return <a href={href} onClick={go} {...rest}>{children}</a>;
}

export const enc = encodeURIComponent;
