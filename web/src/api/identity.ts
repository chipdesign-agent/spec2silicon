/** 实例认证契约；传输由 enterprise.ts 统一提供 Cookie、CSRF 与错误处理。 */
export interface AuthPolicy {
  policy_revision: number;
  active_version: string | null;
  draft_version: string | null;
  local_enabled: boolean;
  activated_versions: string[];
  needs_retest?: boolean;
}
export interface OidcDraft {
  issuer: string;
  client_id: string;
  scopes: string;
  groups_claim: string;
  token_auth_method: "client_secret_basic" | "client_secret_post" | "none";
  secret_action: "keep" | "replace" | "clear";
  client_secret?: string;
  grants: Array<{ tenant: string; role: string; groups: string[]; project?: string; workspace?: string; owner?: string }>;
}
export interface OidcVersion {
  version: string;
  config: Omit<OidcDraft, "secret_action" | "client_secret">;
  secret_hint: string;
  secret_present: boolean;
  created_at: string;
  source: string;
}
export interface IdentityConfig {
  policy: AuthPolicy;
  active: OidcVersion | null;
  draft: OidcVersion | null;
  redirect_uri: string;
  test_redirect_uri: string;
  recovery_configured: boolean;
  auth_mode: string;
}
export interface IdentityUser {
  subject: string;
  username: string | null;
  display_name: string;
  enabled: boolean;
  is_instance_admin: boolean;
  must_change_password: boolean;
  local_account: boolean;
}
export interface AuthOperation {
  operation_id: string;
  kind: string;
  state: string;
  detail?: string;
  version?: string;
  expires_at?: string;
  elapsed_ms?: number;
  subject?: string;
  issuer?: string;
  roles?: unknown[];
  discovery?: { issuer: string; authorization_endpoint: string; token_endpoint: string; jwks_uri: string; id_token_signing_alg_values_supported: string[] };
}
export interface IdentityClient {
  config(signal?: AbortSignal): Promise<IdentityConfig>;
  save(draft: OidcDraft, revision: number): Promise<OidcVersion>;
  versions(): Promise<{ items: OidcVersion[] }>;
  connectionTest(version: string, key: string): Promise<AuthOperation>;
  loginTest(version: string): Promise<{ operation_id: string; launch_url: string }>;
  operation(id: string, signal?: AbortSignal): Promise<AuthOperation>;
  transition(action: "activate" | "disable" | "rollback", revision: number, version?: string): Promise<AuthPolicy>;
  localEnabled(enabled: boolean, revision: number): Promise<AuthPolicy>;
  users(after?: string): Promise<{ items: IdentityUser[]; next: string | null }>;
  createUser(body: { username: string; password: string; instance_admin: boolean }): Promise<IdentityUser>;
  updateUser(subject: string, body: { enabled?: boolean; instance_admin?: boolean; display_name?: string; password?: string }): Promise<IdentityUser>;
  revokeSessions(subject: string): Promise<unknown>;
  sessions(subject: string): Promise<{ items: Array<{ session_id: string; method: string; expires_at: string; revoked: boolean }> }>;
  tokens(after?: string): Promise<{ items: Array<{ token_id: string; subject: string; scope_key: string; issued_by: string; enabled: boolean; expires_at: string; revoked_at: string | null }>; next: string | null }>; 
  tokenEnabled(id: string, enabled: boolean): Promise<unknown>;
  events(): Promise<{ items: Array<{ event: string; subject: string; created_at: string; outcome: string }> }>;
}
export function bindIdentity(
  get: <T>(path: string, signal?: AbortSignal) => Promise<T>,
  mutate: <T>(method: string, path: string, body: unknown, headers: Record<string, string>) => Promise<T>,
): IdentityClient {
  const root = "/api/v3/settings/identity";
  const headers = (revision?: number) => ({ "Idempotency-Key": crypto.randomUUID(), ...(revision === undefined ? {} : { "If-Match": String(revision) }) });
  const mutation = (revision: number, local_enabled?: boolean, version = "") => ({ expected_revision: revision, local_enabled, version });
  return {
    config: (signal) => get(root + "/config", signal),
    save: (draft, revision) => mutate("POST", root + "/oidc/versions", draft, headers(revision)),
    versions: () => get(root + "/oidc/versions"),
    connectionTest: (version, key) => mutate("POST", `${root}/oidc/versions/${encodeURIComponent(version)}/connection-tests`, {}, { "Idempotency-Key": key }),
    loginTest: (version) => mutate("POST", `${root}/oidc/versions/${encodeURIComponent(version)}/login-tests`, {}, headers()),
    operation: (id, signal) => get(`${root}/operations/${encodeURIComponent(id)}`, signal),
    transition: (action, revision, version) => mutate("POST", `${root}/oidc/${action}`, mutation(revision, undefined, version), headers(revision)),
    localEnabled: (enabled, revision) => mutate("PATCH", root + "/policy", mutation(revision, enabled), headers(revision)),
    users: (after = "") => get(root + "/users?after=" + encodeURIComponent(after)),
    createUser: (body) => mutate("POST", root + "/users", body, headers()),
    updateUser: (subject, body) => mutate("PATCH", `${root}/users/${encodeURIComponent(subject)}`, body, headers()),
    revokeSessions: (subject) => mutate("DELETE", `${root}/users/${encodeURIComponent(subject)}/sessions`, undefined, headers()),
    sessions: (subject) => get(`${root}/users/${encodeURIComponent(subject)}/sessions`),
    tokens: (after = "") => get(root + "/tokens?after=" + encodeURIComponent(after)),
    tokenEnabled: (id, enabled) => mutate("PATCH", `${root}/tokens/${encodeURIComponent(id)}`, { enabled }, headers()),
    events: () => get(root + "/events"),
  };
}
