/**
 * IDE v1 Project 级客户端。
 *
 * 与 ideDesigns 同源：固定 opt-in `application/vnd.chipdesign.ide.v1+json`，
 * 会话、CSRF、401 与错误体解析全部复用 enterprise 传输层，不做静默降级。
 *
 * 契约边界：Project metadata 只保存产品属性；成员与 RBAC 真相不在这里，
 * 活动流只投影 scope_level='project' 的审计行。
 */
import type { IdeTransport } from "./ideDesigns";

export interface IdeProjectRef {
  tenant: string;
  project: string;
}

export type IdeProjectStatus = "active" | "archived";

export interface IdeProjectMetadata {
  description: string;
  status: IdeProjectStatus;
}

export interface IdeProjectView {
  schema: 1;
  tenant_id: string;
  project_id: string;
  display_name: string;
  metadata: IdeProjectMetadata;
  owner_subject: string | null;
  metadata_version: number;
  /** 实时投影：来自 platform_designs / platform_workspaces，不是缓存计数。 */
  design_count: number;
  workspace_count: number;
  created_at: string;
  updated_by: string | null;
  updated_at: string | null;
}

export interface IdeProjectPatch {
  schema: 1;
  description?: string;
  status?: IdeProjectStatus;
}

export interface IdeProjectActivity {
  audit_id: number;
  subject: string;
  action: string;
  target_type: string;
  target_id: string;
  outcome: string;
  /** 审计上下文原样投影；前端不解释其结构。 */
  context: Record<string, unknown>;
  created_at: string;
}

export interface IdeProjectActivityList {
  schema: 1;
  items: IdeProjectActivity[];
}

export interface IdeProjectResource<T> {
  body: T;
  etag: string | null;
}

/** 同一会话的 Project 契约业务模块；路径固定在显式 tenant/project 上。 */
export function bindIdeProjects(transport: IdeTransport, ref: IdeProjectRef) {
  const base = `/api/v3/projects/${encodeURIComponent(ref.tenant)}/${encodeURIComponent(ref.project)}`;

  async function read<T>(path: string, signal?: AbortSignal): Promise<IdeProjectResource<T>> {
    const response = await transport(path, { signal });
    return { body: (await response.json()) as T, etag: response.headers.get("ETag") };
  }

  return {
    project: (signal?: AbortSignal) => read<IdeProjectView>(base, signal),
    /** 写入前置条件只能来自刚读到的 ETag；服务端 412/409 一律原样展示。 */
    patchProject: async (body: IdeProjectPatch, ifMatch: string): Promise<IdeProjectResource<IdeProjectView>> => {
      const response = await transport(base, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", "If-Match": ifMatch },
        body: JSON.stringify(body),
      }, true);
      return { body: (await response.json()) as IdeProjectView, etag: response.headers.get("ETag") };
    },
    activities: async (limit = 50, signal?: AbortSignal): Promise<IdeProjectActivityList> => {
      const response = await transport(`${base}/activities?limit=${limit}`, { signal });
      return (await response.json()) as IdeProjectActivityList;
    },
  };
}

export type IdeProjectClient = ReturnType<typeof bindIdeProjects>;
