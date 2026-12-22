/** 产品工具栏：EDA 流程入口、品牌、设计空间切换和账户操作共用一行。 */
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { sessionSubject, useProductSession } from "./ProductSessionContext";
import { ChipDesignMark } from "./ChipDesignMark";
import { WorkspaceSwitcher } from "./WorkspaceSwitcher";
import { UserAvatar } from "./UserAvatar";
import { useT } from "../i18n/I18nContext";

export interface TopBarProps {
  compact?: boolean;
}

/** 账户菜单由左下角侧栏承载，登出失败保持会话与可重试操作。 */
export function AccountMenu() {
  const { client, session } = useProductSession();
  const navigate = useNavigate();
  const t = useT();
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => {
      if (event.target instanceof Node && !menuRef.current?.contains(event.target)) {
        menuRef.current?.removeAttribute("open");
      }
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && menuRef.current?.open) {
        menuRef.current.removeAttribute("open");
        menuRef.current.querySelector("summary")?.focus();
      }
    };
    window.addEventListener("pointerdown", closeOutside);
    window.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("pointerdown", closeOutside);
      window.removeEventListener("keydown", escape);
    };
  }, []);

  async function signOut() {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError(null);
    try {
      await client.logout();
      navigate("/projects", { replace: true });
      session.refresh();
    } catch {
      setSignOutError(t("topbar.signOutFailed"));
    } finally {
      setSigningOut(false);
    }
  }

  return session.data ? (
            <details className="user-menu sidebar-account" ref={menuRef}>
              <summary title={sessionSubject(session.data)} aria-label={`Account: ${sessionSubject(session.data)}`}>
                <UserAvatar name={sessionSubject(session.data)} />
                <span className="user-menu-name">{sessionSubject(session.data)}</span>
                <svg className="user-menu-caret" width="12" height="12" viewBox="0 0 24 24" fill="none"
                  stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
              </summary>
              <div className="user-menu-panel stack" onClick={(event) => {
                if ((event.target as HTMLElement).closest("a")) menuRef.current?.removeAttribute("open");
              }}>
                <div className="user-identity">
                  <UserAvatar name={sessionSubject(session.data)} />
                  <div className="user-identity-copy">
                    <strong title={sessionSubject(session.data)}>{sessionSubject(session.data)}</strong>
                    <p className="muted mono">{session.data.subject}</p>
                  </div>
                </div>
                <Link to="/settings/account/security">{t("topbar.security")}</Link>
                <Link to="/settings/account/access">{t("topbar.myAccess")}</Link>
                <Link to="/settings/model">{t("topbar.modelAccount")}</Link>
                <button type="button" className="button" onClick={() => void signOut()} disabled={signingOut}>
                  {signingOut ? t("topbar.signingOut") : t("topbar.signOut")}
                </button>
                {signOutError ? <p role="alert" className="inline-error">{signOutError}</p> : null}
              </div>
            </details>
          ) : (
            <span className="muted sidebar-account-status" role="status">{session.loading ? t("topbar.checkingSession") : t("topbar.sessionUnavailable")}</span>
          );
}

export function TopBar({ compact = false }: TopBarProps) {
  return <header className={`topbar product-topbar${compact ? " product-topbar-compact" : ""}`}>
    <div className="topbar-row"><div className="topbar-main">
      <Link to="/projects" className="brand"><ChipDesignMark /><span>ChipDesign</span></Link>
      <WorkspaceSwitcher />
    </div></div>
  </header>;
}
