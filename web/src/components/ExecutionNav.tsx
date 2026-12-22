import { Link } from "react-router-dom";

export type ExecutionView = "runs" | "tasks" | "reports";

const VIEWS: readonly { id: ExecutionView; label: string }[] = [
  { id: "runs", label: "Runs" },
  { id: "tasks", label: "Verification tasks" },
  { id: "reports", label: "Reports" },
];

export function ExecutionNav({ root, current, designId }: { root: string; current: ExecutionView; designId?: string }) {
  const suffix = designId ? `?${new URLSearchParams({ design: designId })}` : "";
  return <nav className="execution-nav" aria-label="Execution center">
    {VIEWS.map((view) => <Link key={view.id} to={`${root}/${view.id}${suffix}`}
      aria-current={current === view.id ? "page" : undefined}
      className={current === view.id ? "execution-nav-link is-current" : "execution-nav-link"}>
      {view.label}
    </Link>)}
  </nav>;
}
