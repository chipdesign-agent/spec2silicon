/** 产品外壳只使用 v3 同源会话，不再由 v2 health 或 token 控制。 */
import { useMemo, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { ApiError } from "../api/shared";
import { createEnterpriseClient, type EnterpriseClient } from "../api/enterprise";
import { useEnterpriseSession } from "../hooks/useEnterpriseSession";
import { loginPageHref } from "../lib/loginRoute";
import { readRecentWorkspace, scopeFromPath } from "../lib/workspaceLink";
import { ProductSessionContext } from "./ProductSessionContext";
import { SidebarNav } from "./SidebarNav";
import { TopBar } from "./TopBar";

interface ProductShellProps {
  children: ReactNode;
  client?: EnterpriseClient;
}

export function ProductShell({ children, client: supplied }: ProductShellProps) {
  const client = useMemo(() => supplied ?? createEnterpriseClient(), [supplied]);
  const session = useEnterpriseSession(client);
  const location = useLocation();
  // 路由中的空间优先；仅在非工作区页面回落到最近访问记录。
  const scope = scopeFromPath(location.pathname) ?? readRecentWorkspace();

  if (session.needsLogin) {
    return <Navigate to={loginPageHref(`${location.pathname}${location.search}`)} replace />;
  }
  if (session.error instanceof ApiError && session.error.status >= 500) {
    return (
      <main className="content stack">
        <h1>Workspace service unavailable</h1>
        <p role="alert" className="inline-error">
          The v3 service could not complete this request. Your workspace data has not been replaced with an empty page.
        </p>
        <button type="button" className="button" onClick={session.refresh} disabled={session.loading}>
          {session.loading ? "Retrying…" : "Retry"}
        </button>
      </main>
    );
  }

  return (
    <ProductSessionContext.Provider value={{ client, session, scope }}>
      <TopBar />
      <div className="shell-body">
        <SidebarNav />
        <main className="content product-content">{children}</main>
      </div>
    </ProductSessionContext.Provider>
  );
}
