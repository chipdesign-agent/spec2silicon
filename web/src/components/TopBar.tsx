/** 产品顶栏：品牌、工作区切换、语言切换与当前账户。 */
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { sessionSubject, useProductSession } from "./ProductSessionContext";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { workspaceHref } from "../lib/workspaceLink";

export function TopBar() {
  const { client, session, scope } = useProductSession();
  const navigate = useNavigate();
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const workspaces = session.spaces.filter((space) => space.project && space.workspace);
  const currentKey = scope ? `${scope.tenant}/${scope.project}/${scope.workspace}` : "";

  async function signOut() {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError(null);
    try {
      await client.logout();
      navigate("/projects", { replace: true });
      session.refresh();
    } catch {
      setSignOutError("Sign out failed. Please try again.");
    } finally {
      setSigningOut(false);
    }
  }

  return (
    <header className="topbar product-topbar">
      <div className="topbar-main">
        <Link to="/projects" className="brand">ChipDesign</Link>
        <label className="workspace-switcher">
          <span className="sr-only">Current workspace</span>
          <select
            value={currentKey}
            disabled={session.loading || workspaces.length === 0}
            onChange={(event) => {
              const [tenant, project, workspace] = event.target.value.split("/");
              if (tenant && project && workspace) {
                navigate(workspaceHref({ tenant, project, workspace }));
              }
            }}
          >
            <option value="">{session.loading ? "Loading workspaces…" : "All projects"}</option>
            {workspaces.map((space) => {
              const value = `${space.tenant}/${space.project}/${space.workspace}`;
              return (
                <option key={value} value={value}>
                  {space.tenant_name} / {space.project_name} / {space.workspace_name}
                </option>
              );
            })}
          </select>
        </label>
      </div>
      <div className="topbar-meta">
        <LanguageSwitcher />
        {session.data ? (
          <details className="user-menu">
            <summary>{sessionSubject(session.data)}</summary>
            <div className="user-menu-panel stack">
              <div>
                <strong>{sessionSubject(session.data)}</strong>
                <p className="muted mono">{session.data.subject}</p>
              </div>
              <Link to="/settings/model">Model &amp; account</Link>
              <button type="button" className="button" onClick={() => void signOut()} disabled={signingOut}>
                {signingOut ? "Signing out…" : "Sign out"}
              </button>
              {signOutError ? <p role="alert" className="inline-error">{signOutError}</p> : null}
            </div>
          </details>
        ) : (
          <span className="muted">{session.loading ? "Checking session…" : "Session unavailable"}</span>
        )}
      </div>
    </header>
  );
}
