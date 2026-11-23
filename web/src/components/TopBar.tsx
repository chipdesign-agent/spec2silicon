/** 顶栏：品牌、服务版本、鉴权模式与登出入口；页面导航在侧边栏。 */
import { Link } from "react-router-dom";

import { useApi } from "../api/provider";
import type { HealthView } from "../api/types";

interface TopBarProps {
  health: HealthView | null;
}

export function TopBar({ health }: TopBarProps) {
  const { baseUrl, token, signOut } = useApi();

  return (
    <header className="topbar">
      <div className="topbar-main">
        <Link to="/" className="brand">
          ChipDesign <span className="muted">v2 console</span>
        </Link>
      </div>
      <div className="topbar-meta">
        <span className="muted mono">{baseUrl}</span>
        <span className="badge badge-muted">
          {health ? `v${health.version}` : "offline"}
        </span>
        <span className="badge badge-muted">
          auth: {health ? health.auth : "unknown"}
        </span>
        {token ? (
          <button type="button" className="link-button" onClick={signOut}>
            Sign out
          </button>
        ) : null}
      </div>
    </header>
  );
}
