/** 应用外壳：顶栏 + 侧边导航 + 路由；health 只在这里取一次，页面共享同一份。 */
import { BrowserRouter, Link, Route, Routes, useLocation } from "react-router-dom";

import { useApi } from "./api/provider";
import { BUILD_LABEL } from "./buildInfo";
import { ConsoleCommands } from "./components/ConsoleCommands";
import { SidebarNav } from "./components/SidebarNav";
import { TokenGate } from "./components/TokenGate";
import { TopBar } from "./components/TopBar";
import {
  EnterpriseAvailabilityProvider,
  useEnterpriseAvailabilityProbe,
} from "./hooks/useEnterpriseAvailability";
import { useHealth } from "./hooks/useHealth";
import { ArtifactsPage } from "./pages/ArtifactsPage";
import { BlocksPage } from "./pages/BlocksPage";
import { CanvasPage } from "./pages/CanvasPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DesignsPage } from "./pages/DesignsPage";
import { EnterprisePage } from "./pages/EnterprisePage";
import { NewRunPage } from "./pages/NewRunPage";
import { RunDetailPage } from "./pages/RunDetailPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";

function NotFound() {
  return (
    <div className="centered">
      <h1>Page not found</h1>
      <p className="muted">
        Go back to the <Link to="/">dashboard</Link>.
      </p>
    </div>
  );
}

function Shell() {
  const { client } = useApi();
  const health = useHealth(client);
  const location = useLocation();
  // 企业功能可用性只由服务端探测决定：不可用时隐藏入口与路由，不摆"未部署"占位页。
  const availability = useEnterpriseAvailabilityProbe();
  const enterpriseAvailable = availability === "available";
  // 画布页是沉浸式工作台：不渲染控制台顶栏与侧栏，主区域直接占满视口；
  // 返回控制台靠工具条里的 "← Console" 链接与 Esc。其余页面保持阅读宽度。
  // API 不可达时不进入沉浸模式：TokenGate 会接管整个页面，保留顶栏的品牌链接才有退路。
  const immersive = location.pathname === "/canvas" && health.error === null;
  const contentClass = immersive ? "content content-blocks" : "content";
  const bodyClass = immersive ? "shell-body shell-body-full" : "shell-body";

  return (
    <EnterpriseAvailabilityProvider value={availability}>
      {immersive ? null : <><TopBar health={health.data} /><ConsoleCommands /></>}
      <TokenGate health={health}>
        <div className={bodyClass}>
          {immersive ? null : (
            <SidebarNav health={health.data} enterpriseAvailable={enterpriseAvailable} />
          )}
          <main className={contentClass}>
            <Routes>
              <Route path="/" element={<DashboardPage health={health} />} />
              <Route path="/runs" element={<RunsPage />} />
              <Route path="/canvas" element={<BlocksPage />} />
              <Route path="/canvas/legacy" element={<CanvasPage />} />
              <Route path="/runs/new" element={<NewRunPage enterpriseEnabled={enterpriseAvailable} />} />
              <Route path="/runs/:runId" element={<RunDetailPage enterpriseEnabled={enterpriseAvailable} />} />
              <Route path="/designs" element={<DesignsPage />} />
              <Route path="/artifacts" element={<ArtifactsPage />} />
              {enterpriseAvailable ? (
                <Route path="/enterprise" element={<EnterprisePage />} />
              ) : null}
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
            {immersive ? null : (
              <footer className="app-footer">
                <details><summary>About</summary><span className="muted mono">{BUILD_LABEL}</span></details>
                <Link to="/settings">Deployment details</Link>
              </footer>
            )}
          </main>
        </div>
      </TokenGate>
    </EnterpriseAvailabilityProvider>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Shell />
    </BrowserRouter>
  );
}
