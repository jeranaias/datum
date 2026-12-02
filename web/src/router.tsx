// A tiny History-API router: real paths (/requirements/R1), deep-linkable, back/forward aware.
// `datum serve` falls back to index.html for any path without a file extension.
import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";

export function navigate(to: string, replace = false) {
  if (to === location.pathname + location.search) return;
  if (replace) history.replaceState(null, "", to); else history.pushState(null, "", to);
  window.dispatchEvent(new Event("datum:navigate"));
  if (!replace) document.querySelector(".main")?.scrollTo({ top: 0 });
}

export function useLocation(): { path: string; query: URLSearchParams } {
  const [loc, setLoc] = useState(() => location.pathname + location.search);
  useEffect(() => {
    const on = () => setLoc(location.pathname + location.search);
    window.addEventListener("popstate", on);
    window.addEventListener("datum:navigate", on);
    return () => { window.removeEventListener("popstate", on); window.removeEventListener("datum:navigate", on); };
  }, []);
  const u = new URL(loc, location.origin);
  return { path: u.pathname.replace(/\/+$/, "") || "/", query: u.searchParams };
}

export function setQuery(key: string, value: string | null) {
  const u = new URL(location.href);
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
  return <a href={to} onClick={go} {...rest}>{children}</a>;
}

export const enc = encodeURIComponent;
