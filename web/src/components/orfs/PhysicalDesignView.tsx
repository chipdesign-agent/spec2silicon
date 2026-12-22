/**
 * 物理设计视图：归档产物清单 + 真实版图的 2D/3D 查看器。
 *
 * 定位与边界，按用户口径「3D 是 IDE 的空间交互层，不是新的业务数据层」执行：
 * 清单只消费 `OrfsReport.artifacts` 的字典键；图形只消费**同一批已归档字节**
 * （`api.orfsArtifact` → `/api/v3/implementation/orfs-runs/{run}/artifacts/{name}`），
 * 不在这里重新解析后端逻辑，也不额外发一次统计请求。
 *
 * 两条不得越过的线：
 * 1. 名单只来自 `OrfsReport.artifacts` 的字典键。后端没给 `6_final.gds`，
 *    这里就显示「无版图正文」，绝不因为 ORFS 一般会产出 GDS 而摆出一项。
 * 2. 拿不到正文、或正文与报告里的 checksum 对不上时不出图（见
 *    `components/physical/PhysicalLayoutExplorer`）；不画占位版图冒充渲染结果。
 */
import type { WorkspaceClient } from "../../api/workspace";
import {
  ORFS_MISSING,
  orfsArtifactRows,
  type OrfsArtifactRole,
  type OrfsArtifactView,
} from "../../api/orfs";
import { PhysicalLayoutExplorer } from "../physical/PhysicalLayoutExplorer";
import { useT, useTf } from "../../i18n/I18nContext";

/** 有正文才能渲染的三类版图文件；名字与后端 `FINAL_ARTIFACTS` 保持一致。 */
const LAYOUT_BODY_NAMES = ["6_final.gds", "6_final.def", "6_final.odb"] as const;

const ROLES: readonly OrfsArtifactRole[] = ["layout", "netlist", "timing", "report", "input", "other"];

/** 字节数只在真有值时换算，缺键保持「—」而不是 0 B。 */
function sizeText(value: number | null): string {
  if (value === null) return ORFS_MISSING;
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KiB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MiB`;
}

/** 校验和太长会把表格撑破；前缀足以区分版本，完整值留在 title 里。 */
function checksumText(value: string | null): string {
  if (!value) return ORFS_MISSING;
  return value.length > 20 ? `${value.slice(0, 18)}…` : value;
}

export function PhysicalDesignView({
  api, runId, artifacts, error, pending = false, artifactsOnly = false,
}: {
  api: WorkspaceClient;
  runId: string;
  /** null = 报告还没产出；空数组 = 报告有了但一条没归档。两者界面上必须不同。 */
  artifacts: readonly OrfsArtifactView[] | null;
  error?: unknown;
  /** 运行仍在跑：此时「没有名单」是还没产出，不是「没有产物」。 */
  pending?: boolean;
  artifactsOnly?: boolean;
}) {
  const t = useT();
  const tf = useTf();

  const rows = artifacts ? orfsArtifactRows(artifacts) : [];
  const layoutCount = rows.filter((row) => row.role === "layout").length;
  const byRole = (role: OrfsArtifactRole) => rows.filter((row) => row.role === role).length;

  return (
    <div className="panel stack" style={{ gap: "10px" }}>
      <div>
        <h4 style={{ margin: "0 0 4px" }}>{t("phys.title")}</h4>
        <p className="muted" style={{ margin: 0, fontSize: "0.8125rem" }}>{t("phys.subtitle")}</p>
      </div>

      {error ? (
        // 读取失败时不再列任何清单：把「读不到」和「没有产物」混在一起显示，
        // 等于替后端下了一个它没有下过的结论。
        <p role="alert" className="inline-error" style={{ margin: 0 }}>{String(error)}</p>
      ) : artifacts === null ? (
        <p className="muted" style={{ margin: 0, fontSize: "0.875rem" }}>
          {pending ? t("phys.loading") : t("phys.noReport")}
        </p>
      ) : rows.length === 0 ? (
        <p className="muted" style={{ margin: 0, fontSize: "0.875rem" }}>{t("phys.none")}</p>
      ) : (
        <>
          <p style={{ margin: 0, fontSize: "0.8125rem" }}>
            {tf("phys.stage.count", { count: rows.length, layout: layoutCount })}
          </p>

          {/* 角色小计：0 也要显示，否则读的人分不清「没有」和「没统计」。 */}
          <ul className="workbench-chips" style={{ margin: 0 }}>
            {ROLES.map((role) => <li key={role}>{`${t(`phys.role.${role}`)} ${byRole(role)}`}</li>)}
          </ul>

          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", fontSize: "0.75rem", borderCollapse: "collapse" }}>
              <thead>
                <tr style={{ textAlign: "left" }}>
                  <th style={{ padding: "4px 8px 4px 0" }}>{t("phys.col.name")}</th>
                  <th style={{ padding: "4px 8px 4px 0" }}>{t("phys.col.role")}</th>
                  <th style={{ padding: "4px 8px 4px 0" }}>{t("phys.col.version")}</th>
                  <th style={{ padding: "4px 8px 4px 0" }}>{t("phys.col.size")}</th>
                  <th style={{ padding: "4px 8px 4px 0" }}>{t("phys.col.media")}</th>
                  <th style={{ padding: "4px 0 4px 0" }}>{t("phys.col.checksum")}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.name} style={{ borderTop: "1px solid var(--border)" }}>
                    <td style={{ padding: "3px 8px 3px 0", fontFamily: "ui-monospace, monospace" }}>{row.name}</td>
                    <td style={{ padding: "3px 8px 3px 0" }}>{t(`phys.role.${row.role}`)}</td>
                    <td style={{ padding: "3px 8px 3px 0" }}>{row.version === null ? ORFS_MISSING : `v${String(row.version).padStart(4, "0")}`}</td>
                    <td style={{ padding: "3px 8px 3px 0" }}>{sizeText(row.size_bytes)}</td>
                    <td style={{ padding: "3px 8px 3px 0" }}>{row.media_type || ORFS_MISSING}</td>
                    <td
                      style={{ padding: "3px 0", fontFamily: "ui-monospace, monospace" }}
                      title={row.checksum ?? undefined}
                    >
                      {checksumText(row.checksum)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{
            border: "1px dashed var(--border)", borderRadius: "6px",
            padding: "8px 10px", fontSize: "0.75rem",
          }}>
            <div className="muted" style={{ marginBottom: "4px", fontWeight: 600 }}>{t("impl.orfs.scope")}</div>
            <ul className="plain-list" style={{ margin: 0, paddingLeft: "16px" }}>
              <li>{tf("phys.renderer.needBody", { names: LAYOUT_BODY_NAMES.join(" / ") })}</li>
              <li>{t("phys.renderer.stackNote")}</li>
              <li>{t("phys.fingerprint")}</li>
            </ul>
          </div>
        </>
      )}

      {/* 版图查看器：只有真有正文可读时才建 WebGL 上下文；其余情况它自己显示空态。 */}
      {!artifactsOnly ? <div className="panel stack" style={{ gap: "8px" }}>
        <div>
          <h4 style={{ margin: "0 0 4px" }}>{t("phys.view.title")}</h4>
          <p className="muted" style={{ margin: 0, fontSize: "0.8125rem" }}>{t("phys.view.subtitle")}</p>
        </div>
        {runId === "" ? (
          <p className="muted" style={{ margin: 0, fontSize: "0.875rem" }}>{t("phys.view.noRun")}</p>
        ) : (
          <PhysicalLayoutExplorer api={api} runId={runId} artifacts={artifacts} />
        )}
      </div> : null}
    </div>
  );
}
