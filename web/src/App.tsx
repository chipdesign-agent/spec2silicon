/** 应用外壳：顶栏 + 侧边导航 + 路由；health 只在这里取一次，页面共享同一份。 */
import { BrowserRouter, Link, Route, Routes, useLocation } from "react-router-dom";

import { useApi } from "./api/provider";
import { SidebarNav } from "./components/SidebarNav";
import { TokenGate } from "./components/TokenGate";
import { TopBar } from "./components/TopBar";
import { useHealth } from "./hooks/useHealth";
import { ArtifactsPage } from "./pages/ArtifactsPage";
import { BlocksPage } from "./pages/BlocksPage";
import { CanvasPage } from "./pages/CanvasPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DesignsPage } from "./pages/DesignsPage";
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
  // 画布页需要铺满内容区；其余页面保持阅读宽度。
  const contentClass = location.pathname === "/canvas" ? "content content-blocks" : "content";

  return (
    <>
      <TopBar health={health.data} />
      <TokenGate health={health}>
        <div className="shell-body">
          <SidebarNav health={health.data} />
          <main className={contentClass}>
            <Routes>
              <Route path="/" element={<DashboardPage health={health} />} />
              <Route path="/runs" element={<RunsPage />} />
              <Route path="/canvas" element={<BlocksPage />} />
              <Route path="/canvas/legacy" element={<CanvasPage />} />
              <Route path="/runs/new" element={<NewRunPage />} />
              <Route path="/runs/:runId" element={<RunDetailPage />} />
              <Route path="/designs" element={<DesignsPage />} />
              <Route path="/artifacts" element={<ArtifactsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </main>
        </div>
      </TokenGate>
    </>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Shell />
    </BrowserRouter>
  );
}
