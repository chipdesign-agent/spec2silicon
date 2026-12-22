/** v3 产品路由：Projects 是入口，旧控制台只保留迁移说明，不加载 v2 页面。 */
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";

import { ErrorBoundary } from "./components/ErrorBoundary";
import { MigrationNotice } from "./components/MigrationNotice";
import { ProductShell } from "./components/ProductShell";
import { GeneralSettingsPage, SettingsLayout } from "./components/SettingsTabs";
import { AccessSettingsPage } from "./pages/AccessSettingsPage";
import { IdentityOidcPage } from "./pages/IdentityOidcPage";
import { LoginPage } from "./pages/LoginPage";
import { ProjectDetailPage } from "./pages/ProjectDetailPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { RemoteProvidersPage } from "./pages/RemoteProvidersPage";
import { SettingsPage as ModelAccountPage } from "./pages/SettingsPage";
import { SimulatorProfilesPage } from "./pages/SimulatorProfilesPage";
import { WorkspaceFlow } from "./pages/WorkspaceFlow";
import { readRecentWorkspace, scopeFromPath, workspaceHref } from "./lib/workspaceLink";

function NotFound() {
  return (
    <section className="panel empty-state stack">
      <h1>Page not found</h1>
      <p className="muted">The page may have moved, or the selected workspace may not provide this capability.</p>
      <Link className="button button-primary" to="/projects">Go to Projects</Link>
    </section>
  );
}

function LegacyEntry({ path }: { path: string }) {
  const location = useLocation();
  return <MigrationNotice path={location.pathname || path} />;
}

function WorkspaceEntryRedirect({ section }: { section: "designs" | "runs" | "reports" }) {
  const scope = scopeFromPath(window.location.pathname) ?? readRecentWorkspace();
  return <Navigate to={scope ? `${workspaceHref(scope)}/${section}` : "/projects"} replace />;
}

function ModelAccountRedirect() {
  const location = useLocation();
  return <Navigate to={`/settings/model${location.search}${location.hash}`} replace />;
}

function AccessRedirect() {
  const location = useLocation();
  return <Navigate to={`/settings/workspace/members${location.search}${location.hash}`} replace />;
}

function ProductRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/projects" replace />} />
      <Route path="/projects" element={<ProjectsPage />} />
      <Route path="/projects/:tenant/:project" element={<ProjectDetailPage />} />
      <Route path="/workspaces" element={<Navigate to="/projects" replace />} />
      <Route path="/workspaces/:tenant/:project/:workspace/*" element={<WorkspaceFlow />} />
      <Route path="/designs" element={<WorkspaceEntryRedirect section="designs" />} />
      <Route path="/runs" element={<WorkspaceEntryRedirect section="runs" />} />
      <Route path="/runs/:runId" element={<LegacyRunEntryRedirect />} />
      <Route path="/canvas" element={<LegacyEntry path="/canvas" />} />
      <Route path="/canvas/legacy" element={<LegacyEntry path="/canvas/legacy" />} />
      <Route path="/runs/new" element={<LegacyEntry path="/runs/new" />} />
      <Route path="/artifacts" element={<LegacyEntry path="/artifacts" />} />
      <Route path="/enterprise" element={<AccessRedirect />} />
      <Route path="/settings" element={<SettingsLayout />}>
        <Route index element={<GeneralSettingsPage />} />
        <Route path="planning" element={<GeneralSettingsPage planning />} />
        <Route path="profiles" element={<SimulatorProfilesPage />} />
        <Route path="model" element={<ModelAccountPage />} />
        <Route path="model-account" element={<ModelAccountRedirect />} />
        <Route path="providers" element={<RemoteProvidersPage />} />
        <Route path="identity" element={<IdentityOidcPage />} />
        <Route path="access" element={<AccessRedirect />} />
        {['account/security', 'account/access', 'workspace/members', 'workspace/tokens', 'admin/users', 'admin/audit', 'admin/history'].map(path =>
          <Route key={path} path={path} element={<AccessSettingsPage embedded />} />)}
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

function LegacyRunEntryRedirect() {
  const location = useLocation();
  const scope = scopeFromPath(location.pathname) ?? readRecentWorkspace();
  const runId = location.pathname.split("/").filter(Boolean).at(-1) ?? "";
  return <Navigate to={scope ? `${workspaceHref(scope)}/runs/${encodeURIComponent(runId)}` : "/projects"} replace />;
}

function RecoverableProductRoutes() {
  const location = useLocation();
  const navigate = useNavigate();
  const scope = scopeFromPath(location.pathname);
  const registry = scope ? `${workspaceHref(scope)}/designs` : "/projects";
  const destination = location.pathname === registry ? "/projects" : registry;
  return <ErrorBoundary key={location.pathname} recoveryHref={destination}
    onDismiss={() => navigate(destination)}>
    <ProductRoutes />
  </ErrorBoundary>;
}

export function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="*" element={<ProductShell><RecoverableProductRoutes /></ProductShell>} />
        </Routes>
      </BrowserRouter>
    </ErrorBoundary>
  );
}
