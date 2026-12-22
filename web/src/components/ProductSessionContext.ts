import { createContext, useContext } from "react";

import type { EnterpriseClient, SessionV3 } from "../api/enterprise";
import type { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import type { WorkspaceScope } from "../lib/workspaceLink";

export interface ProductSessionContextValue {
  client: EnterpriseClient;
  session: ReturnType<typeof useEnterpriseSession>;
  scope: WorkspaceScope | null;
  workbench?: { open: boolean; toggle: () => void; hasActivity: boolean };
}

export const ProductSessionContext = createContext<ProductSessionContextValue | null>(null);

export function useProductSession(): ProductSessionContextValue {
  const value = useContext(ProductSessionContext);
  if (!value) throw new Error("Product session is unavailable outside ProductShell.");
  return value;
}

export function sessionSubject(session: SessionV3): string {
  return session.display_name?.trim() || session.subject;
}
