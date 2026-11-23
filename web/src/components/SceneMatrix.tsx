/** 需求场景登记与真实 functional 事件分列；历史报告仅使用归档快照。 */
import type { ApiClient } from "../api/client";
import type { ArtifactRef, SceneManifest, SimulationEvidence } from "../api/types";
import { functionalCoverageForMatrix, sceneBins } from "../lib/honesty";
import { DownloadButton } from "./DownloadButton";

interface SceneMatrixProps {
  matrix: SceneManifest | null | undefined;
  mode: "registered" | "archived";
  simulation?: SimulationEvidence | null;
  source?: ArtifactRef | null;
  client?: ApiClient;
  runId?: string;
}

export function SceneMatrix({ matrix, mode, simulation, source, client, runId }: SceneMatrixProps) {
  if (!matrix) {
    return <p className="muted">legacy / unknown：没有增强场景矩阵，不补填覆盖或证明。</p>;
  }
  const assessment = mode === "archived" ? functionalCoverageForMatrix(matrix, simulation, source) : null;
  const total = matrix.scenes.reduce((sum, scene) => sum + sceneBins(scene).length, 0);
  return (
    <div className="stack">
      <p className="muted">
        {matrix.verification_package} · specification v{matrix.specification_version} · {matrix.suite}
        {mode === "registered" ? " · 静态登记，not_run" : " · 本报告归档矩阵"}。
        登记映射不代表仿真、覆盖或 Formal 成功。
      </p>
      <dl className="kv">
        <dt>参数适用范围</dt>
        <dd className="mono">{Object.entries(matrix.parameter_values).map(([key, values]) =>
          `${key} ∈ {${values.join(", ")}}`).join(" · ") || "固定接口，无编译参数"}</dd>
        <dt>固定 mandatory bins</dt><dd>{total || "unknown"}</dd>
        <dt>真实 functional 命中</dt>
        <dd>{assessment ? `${assessment.hit}/${assessment.total} (${(100 * assessment.hit / assessment.total).toFixed(1)}%)`
          : mode === "registered" ? "not_run" : "unknown"}</dd>
      </dl>
      {mode === "archived" && !assessment ? (
        <p className="muted">{simulation?.functional?.status === "unknown" ? simulation.functional.reason
          : "缺少完整且身份一致的 collector 报告；不从 test PASS 推算覆盖。"}</p>
      ) : null}
      <div className="table-scroll">
        <table className="table table-tight">
          <thead><tr><th>公开场景 / 需求</th><th>Suite / test</th><th>固定 bins</th>
            <th>实际命中</th><th>Formal 登记属性（非证明）</th></tr></thead>
          <tbody>{matrix.scenes.map((scene) => {
            const bins = sceneBins(scene);
            const hit = assessment ? bins.filter((bin) => !assessment.missing.has(bin)).length : null;
            return <tr key={scene.id}>
              <td>{scene.title}<br /><span className="mono muted">{scene.requirements.join(", ")}</span></td>
              <td className="mono">{matrix.suite}<br />{scene.test}</td>
              <td>{bins.length || "unknown"}<details><summary>交叉维度</summary>
                <ul className="plain-list">{Object.entries(scene.bin_axes).map(([name, values]) =>
                  <li key={name} className="mono">{name}: {values.join(", ")}</li>)}</ul>
              </details></td>
              <td>{hit === null ? mode === "registered" ? "not_run" : "unknown" : `${hit}/${bins.length}`}</td>
              <td className="mono">{scene.formal_properties.join(", ") || "未登记"}</td>
            </tr>;
          })}</tbody>
        </table>
      </div>
      <p className="muted">隐藏场景：{matrix.private_ids.join(", ")}；仅不透明 ID，不展示私有驱动或原始诊断。</p>
      {source && client && runId ? <DownloadButton client={client} runId={runId} artifact={source} label="归档场景登记" /> : null}
      {assessment && simulation?.functional?.report && client && runId ? (
        <DownloadButton client={client} runId={runId} artifact={simulation.functional.report} label="公开 functional 原始报告" />
      ) : null}
    </div>
  );
}
