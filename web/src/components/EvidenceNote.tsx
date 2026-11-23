/** 证据边界说明：形式/综合/后端结论都不能替代仿真，也不能当成签核。 */
import type { ReactNode } from "react";

export function EvidenceNote({ children }: { children: ReactNode }) {
  return <p className="evidence-note">{children}</p>;
}
