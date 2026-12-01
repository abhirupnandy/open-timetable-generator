const KINDS: Record<string, string> = {
  succeeded: "ok",
  OPTIMAL: "ok",
  ok: "ok",
  on: "ok",
  FEASIBLE: "info",
  running: "info",
  infeasible: "warn",
  failed: "bad",
  mismatch: "bad",
};

export function Badge({ children, kind, title }: { children: string; kind?: string; title?: string }) {
  return (
    <span className={`badge ${kind ?? KINDS[children] ?? ""}`} title={title}>
      {children}
    </span>
  );
}
