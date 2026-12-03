"use client";

import type { ReactNode } from "react";

export function Link({ to, children, ...props }: { to: string; children: ReactNode; className?: string; target?: string; rel?: string }) {
  return <a href={to} {...props}>{children}</a>;
}

export function useNavigate() {
  return (to: string) => { window.location.assign(to); };
}

export function useParams() {
  const pathname = typeof window === "undefined" ? "/" : window.location.pathname;
  const parts = pathname.split("/").filter(Boolean);
  return { runId: parts[0] === "runs" ? parts[1] : undefined, resource: parts[0] === "data" ? parts[1] : undefined };
}

export function useSearchParams() {
  const params = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
  return [params, (values: Record<string, string>) => {
    const next = new URLSearchParams(Object.keys(values).length ? params.toString() : "");
    Object.entries(values).forEach(([key, value]) => next.set(key, value));
    window.history.replaceState({}, "", next.toString() ? `?${next.toString()}` : window.location.pathname);
  }] as const;
}

export function NavLink({ to, children, end, ...props }: { to: string; children: ReactNode; end?: boolean; className?: string }) {
  const pathname = typeof window === "undefined" ? "/" : window.location.pathname;
  const active = end ? pathname === to : pathname === to || pathname.startsWith(`${to}/`);
  return <a href={to} className={active ? "active" : undefined} {...props}>{children}</a>;
}
