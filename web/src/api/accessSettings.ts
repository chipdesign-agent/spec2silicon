/** 分层设置契约；所有请求复用企业客户端的 Cookie / CSRF 传输。 */
import type { ServiceTokenCreatedV3, SpaceRefV3, VisibilityV3 } from "./enterprise";
import { parseImplementationFlows, type ImplementationFlowListView } from "./implementation";

export interface SettingsPageResult<T> {
  items: T[]; next_cursor: string | null; has_more: boolean; total: number; count: number; complete: boolean;
}
export interface TokenRow {
  token_id: string; name: string; subject: string; role: string; scope_key: string;
  created_at: string; expires_at: string; revoked_at: string | null;
  issued_by: string; last_used_at: string | null; enabled: boolean;
  status: "active" | "disabled" | "expired" | "revoked";
}
export interface SessionRow {
  session_id: string; current: boolean; method: string; user_agent: string;
  created_at: string; expires_at: string; last_seen_at: string | null;
  revoked: boolean; status: "active" | "expired" | "revoked";
}
export interface AuditRow {
  id: string; created_at: string; subject: string; action: string; outcome: string;
  target_id: string; reason: string; request_id: string; source: string; semantics: string;
}
export interface ProjectSpaceBody {
  members?: {username:string;role:string}[];
  restrict_exports?: boolean;
  tenant: string; display_name: string; visibility: VisibilityV3; project?: string;
  implementation_flow_id?: string;
}
export type HistoryBody = SpaceRefV3 & { legacy_run_id: string; note?: string };
export interface AccessSettingsClient {
  tokens(space: SpaceRefV3, cursor?: string, signal?: AbortSignal): Promise<SettingsPageResult<TokenRow>>;
  issue(space: SpaceRefV3, body: { name: string; role: "viewer" | "developer"; ttl_s: number }): Promise<ServiceTokenCreatedV3>;
  sessions(cursor?: string, signal?: AbortSignal): Promise<SettingsPageResult<SessionRow>>;
  revokeSession(id: string): Promise<{ revoked: number }>;
  revokeOthers(): Promise<{ revoked: number }>;
  audit(domain: string, filters: Record<string, string>, cursor?: string, signal?: AbortSignal): Promise<SettingsPageResult<AuditRow>>;
  createSpace(body: ProjectSpaceBody, key: string): Promise<SpaceRefV3 & { display_name: string }>;
  configurableFlows(signal?: AbortSignal): Promise<ImplementationFlowListView>;
  validateHistory(body: HistoryBody): Promise<{ verified: boolean; detail: string }>;
}
export function bindAccessSettings(
  get: <T>(path: string, signal?: AbortSignal) => Promise<T>,
  mutate: <T>(method: string, path: string, body: unknown, headers: Record<string, string>) => Promise<T>,
): AccessSettingsClient {
  const spaceRoot = (s: SpaceRefV3) => `/api/v3/workspaces/${[s.tenant, s.project, s.workspace].map(encodeURIComponent).join("/")}/service-tokens`;
  const query = (cursor: string, filters: Record<string, string> = {}) => {
    const params = new URLSearchParams({ limit: "50", ...filters });
    if (cursor) params.set("cursor", cursor);
    return params;
  };
  return {
    tokens: (space, cursor = "", signal) => get(`${spaceRoot(space)}?${query(cursor)}`, signal),
    issue: (space, body) => mutate("POST", spaceRoot(space), body, {}),
    sessions: (cursor = "", signal) => get(`/api/v3/auth/sessions?${query(cursor)}`, signal),
    revokeSession: (id) => mutate("DELETE", `/api/v3/auth/sessions/${encodeURIComponent(id)}`, undefined, {}),
    revokeOthers: () => mutate("POST", "/api/v3/auth/sessions/revoke-others", {}, {}),
    audit: (domain, filters, cursor = "", signal) => get(`/api/v3/access/audit/${encodeURIComponent(domain)}?${query(cursor, filters)}`, signal),
    createSpace: (body, key) => mutate("POST", "/api/v3/project-spaces", body, { "Idempotency-Key": key }),
    configurableFlows: async (signal) =>
      parseImplementationFlows(await get("/api/v3/implementation/configurable-flows", signal)),
    validateHistory: (body) => mutate("POST", "/api/v3/legacy-runs/validate", body, {}),
  };
}
