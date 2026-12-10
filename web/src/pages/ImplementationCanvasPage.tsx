/**
 * Implementation Canvas — FPGA / ASIC 实现流可视化。
 *
 * 展示：
 * - 可用实现流程（FPGA/ASIC），从后端 Capability Registry 获取
 * - 每个 Flow 的阶段依赖图
 * - 工具绑定和执行状态
 * - 产物查看入口
 *
 * 不硬编码工具能力：所有数据来自后端 API。
 */
import { useEffect, useMemo, useState } from "react";

import { OrfsRunPanel } from "../components/orfs/OrfsRunPanel";
import { DesignShell } from "../components/design/DesignShell";
import type { IdeDesignClient } from "../api/ideDesigns";
import type { WorkspaceClient } from "../api/workspace";
import { useT } from "../i18n/I18nContext";

/** 环境信息（从后端 API 获取） */
interface EnvironmentInfo {
  environment_id: string;
  name: string;
  description: string;
  runtime_type: string;
  toolchain: { tools: { name: string; version: string }[] };
  capability_bindings: string[];
  resource_profile_id: string;
  security_profile_id: string;
  status: string;
}

/** 阶段状态颜色映射 */
const STATE_COLORS: Record<string, string> = {
  PENDING: "#6b7280",
  READY: "#3b82f6",
  RUNNING: "#f59e0b",
  PASSED: "#10b981",
  FAILED: "#ef4444",
  BLOCKED: "#f97316",
  SKIPPED: "#9ca3af",
  NOT_APPLICABLE: "#d1d5db",
};

/** 内置 Flow 定义（生产环境从后端 API 获取） */
interface FlowStage {
  stage_id: string;
  kind: string;
  tool_category: string | null;
  tool_target: string | null;
  description: string;
}

interface ImplementationFlow {
  flow_id: string;
  display_name: string;
  domain: "fpga" | "asic";
  description: string;
  stages: FlowStage[];
}

const BUILTIN_FLOWS: ImplementationFlow[] = [
  {
    flow_id: "fpga-opensource",
    display_name: "FPGA Open-Source (Yosys + nextpnr)",
    domain: "fpga",
    description: "Yosys synthesis → nextpnr place & route",
    stages: [
      { stage_id: "synth", kind: "synthesis", tool_category: "synthesis", tool_target: "fpga", description: "Yosys FPGA Synthesis" },
      { stage_id: "place", kind: "placement", tool_category: "place_and_route", tool_target: "fpga", description: "nextpnr Placement" },
      { stage_id: "route", kind: "routing", tool_category: "place_and_route", tool_target: "fpga", description: "nextpnr Routing" },
    ],
  },
  {
    flow_id: "fpga-vivado",
    display_name: "FPGA Vivado (Synthesis → Bitstream)",
    domain: "fpga",
    description: "Complete Vivado implementation flow",
    stages: [
      { stage_id: "synth", kind: "synthesis", tool_category: "synthesis", tool_target: "fpga", description: "Vivado Synthesis" },
      { stage_id: "place", kind: "placement", tool_category: "place_and_route", tool_target: "fpga", description: "Vivado Placement" },
      { stage_id: "route", kind: "routing", tool_category: "place_and_route", tool_target: "fpga", description: "Vivado Routing" },
      { stage_id: "timing", kind: "sta", tool_category: "static_timing", tool_target: "fpga", description: "Vivado Timing Analysis" },
      { stage_id: "bitstream", kind: "bitstream", tool_category: "bitstream", tool_target: "fpga", description: "Vivado Bitstream" },
    ],
  },
  {
    flow_id: "asic-opensource",
    display_name: "ASIC Open-Source (Yosys + OpenROAD + OpenSTA)",
    domain: "asic",
    description: "Yosys synthesis → OpenROAD physical design → OpenSTA timing",
    stages: [
      { stage_id: "synth", kind: "synthesis", tool_category: "synthesis", tool_target: "asic", description: "Yosys ASIC Synthesis" },
      { stage_id: "backend", kind: "openroad", tool_category: "place_and_route", tool_target: "asic", description: "OpenROAD Physical Design" },
      { stage_id: "sta", kind: "sta", tool_category: "static_timing", tool_target: "asic", description: "OpenSTA Timing Analysis" },
    ],
  },
  {
    flow_id: "asic-synopsys",
    display_name: "ASIC Synopsys (DC → FC → PrimeTime)",
    domain: "asic",
    description: "Design Compiler → Fusion Compiler → PrimeTime",
    stages: [
      { stage_id: "synth", kind: "synthesis", tool_category: "synthesis", tool_target: "asic", description: "Design Compiler" },
      { stage_id: "physical", kind: "openroad", tool_category: "place_and_route", tool_target: "asic", description: "Fusion Compiler" },
      { stage_id: "sta", kind: "sta", tool_category: "static_timing", tool_target: "asic", description: "PrimeTime STA" },
    ],
  },
];

/** 阶段图标 */
function StageIcon({ kind }: { kind: string }) {
  const icons: Record<string, string> = {
    synthesis: "M13 10V3L4 14h7v7l9-11h-7z",
    placement: "M4 4h6v6H4V4zm10 0h6v6h-6V4zM4 14h6v6H4v-6zm10 0h6v6h-6v-6z",
    routing: "M9 17H7A5 5 0 017 7h2m6 10h2a5 5 0 000-10h-2",
    sta: "M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z",
    bitstream: "M10 20l4-16m4 4l4 4-4 4M6 16l-4-4 4-4",
    openroad: "M9 3v2m6-2v2M9 19v2m6-2v2M3 9h2m14 0h2M3 15h2m14 0h2M9 9h6v6H9V9z",
    drc: "M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z",
    lvs: "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z",
  };
  const d = icons[kind] || icons.synthesis;
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" fill="none"
      stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}

/** 单个 Flow 卡片 */
function FlowCard({ flow }: { flow: ImplementationFlow }) {
  const domainColor = flow.domain === "fpga" ? "#3b82f6" : "#8b5cf6";

  return (
    <div className="panel" style={{ borderLeft: `3px solid ${domainColor}` }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start" }}>
        <div>
          <h3 style={{ margin: "0 0 4px" }}>{flow.display_name}</h3>
          <p className="muted" style={{ margin: 0, fontSize: "0.875rem" }}>{flow.description}</p>
        </div>
        <span style={{
          background: domainColor, color: "white", padding: "2px 8px",
          borderRadius: "4px", fontSize: "0.75rem", fontWeight: 600, textTransform: "uppercase",
        }}>
          {flow.domain}
        </span>
      </div>
      <div style={{ marginTop: "16px", display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
        {flow.stages.map((stage, i) => (
          <div key={stage.stage_id} style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <div
              title={stage.description}
              style={{
                display: "flex", alignItems: "center", gap: "6px",
                padding: "6px 12px", borderRadius: "6px",
                background: "var(--surface-alt)",
                border: "1px solid var(--border)",
                fontSize: "0.8125rem",
              }}
            >
              <StageIcon kind={stage.kind} />
              <div>
                <div style={{ fontWeight: 500 }}>{stage.stage_id}</div>
                <div className="muted" style={{ fontSize: "0.6875rem" }}>{stage.kind}</div>
              </div>
            </div>
            {i < flow.stages.length - 1 && (
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#9ca3af" strokeWidth="2">
                <path d="M9 5l7 7-7 7" />
              </svg>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

/** Implementation Canvas 主页面 */
export function ImplementationCanvasPage({
  designId, api, ide, root, canManage = true,
}: {
  designId: string;
  api: WorkspaceClient;
  ide: IdeDesignClient;
  /** 设计外壳的 workspace 根路径；导航与面包屑靠它拼接真实路由。 */
  root: string;
  canManage?: boolean;
}) {
  const t = useT();
  const [filter, setFilter] = useState<"all" | "fpga" | "asic">("all");
  const [apiFlows, setApiFlows] = useState<ImplementationFlow[] | null>(null);
  const [environments, setEnvironments] = useState<EnvironmentInfo[]>([]);
  const [loading, setLoading] = useState(true);

  // 尝试从后端 API 获取 Flow 定义和环境列表
  useEffect(() => {
    let cancelled = false;
    setLoading(true);

    // 获取 Flow 定义
    fetch("/api/v3/implementation/flows")
      .then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then(data => {
        if (!cancelled && data?.flows) {
          setApiFlows(data.flows.map((f: any) => ({
            flow_id: f.flow_id,
            display_name: f.display_name,
            domain: f.domain,
            description: f.description,
            stages: f.stages.map((s: any) => ({
              stage_id: s.stage_id,
              kind: s.kind,
              tool_category: s.tool_category,
              tool_target: s.tool_target,
              description: s.description,
            })),
          })));
        }
      })
      .catch(() => { /* API 不可用，使用内置数据 */ });

    // 获取环境列表
    fetch("/api/v3/implementation/environments")
      .then(res => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then(data => {
        if (!cancelled && data?.environments) {
          setEnvironments(data.environments);
        }
      })
      .catch(() => { /* API 不可用 */ })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => { cancelled = true; };
  }, []);

  const sourceFlows = apiFlows ?? BUILTIN_FLOWS;

  const flows = useMemo(() => {
    if (filter === "all") return sourceFlows;
    return sourceFlows.filter(f => f.domain === filter);
  }, [filter, sourceFlows]);

  const filterButtons = (
    <div style={{ display: "flex", gap: "4px" }}>
      {(["all", "fpga", "asic"] as const).map(f => (
        <button
          key={f}
          onClick={() => setFilter(f)}
          className={`button ${filter === f ? "button-primary" : ""}`}
          style={{ padding: "4px 12px", fontSize: "0.8125rem" }}
        >
          {f === "all" ? t("impl.filterAll") : f.toUpperCase()}
        </button>
      ))}
    </div>
  );

  // 套 Design Shell：否则本页没有面包屑与分区导航，只能靠手敲 URL 进出。
  return (
    <DesignShell root={root} designId={designId} current="implementation"
      eyebrow={t("impl.eyebrow")} title={t("impl.title")} description={t("impl.subtitle")}
      actions={filterButtons}>
      <div className="stack" style={{ gap: "16px" }}>

      {loading ? (
        <div className="panel empty-state">
          <p className="muted">{t("impl.loading")}</p>
        </div>
      ) : flows.length === 0 ? (
        <div className="panel empty-state">
          <p>{t("impl.noFlows")}</p>
        </div>
      ) : (
        <div className="stack" style={{ gap: "12px" }}>
          {flows.map(flow => (
            <FlowCard key={flow.flow_id} flow={flow} />
          ))}
        </div>
      )}

      <OrfsRunPanel api={api} ide={ide} designId={designId} canManage={canManage} />

      <div className="panel" style={{ marginTop: "8px" }}>
        <h4 style={{ margin: "0 0 8px" }}>{t("impl.legend")}</h4>
        <div style={{ display: "flex", gap: "16px", flexWrap: "wrap", fontSize: "0.8125rem" }}>
          {Object.entries(STATE_COLORS).map(([state, color]) => (
            <div key={state} style={{ display: "flex", alignItems: "center", gap: "4px" }}>
              <span style={{ width: "10px", height: "10px", borderRadius: "50%", background: color, display: "inline-block" }} />
              <span>{state}</span>
            </div>
          ))}
        </div>
      </div>

      {environments.length > 0 && (
        <div className="panel" style={{ marginTop: "8px" }}>
          <h4 style={{ margin: "0 0 8px" }}>{t("impl.environments")}</h4>
          <div style={{ display: "flex", gap: "12px", flexWrap: "wrap" }}>
            {environments.map(env => (
              <div key={env.environment_id} style={{
                padding: "8px 12px", borderRadius: "6px",
                background: "var(--surface-alt)",
                border: "1px solid var(--border)",
                fontSize: "0.8125rem", minWidth: "200px",
              }}>
                <div style={{ fontWeight: 600, marginBottom: "4px" }}>{env.name}</div>
                <div className="muted" style={{ fontSize: "0.75rem", marginBottom: "4px" }}>{env.description}</div>
                <div style={{ fontSize: "0.75rem" }}>
                  <span style={{ color: "#6b7280" }}>Runtime: </span>
                  <span>{env.runtime_type}</span>
                </div>
                <div style={{ fontSize: "0.75rem" }}>
                  <span style={{ color: "#6b7280" }}>Tools: </span>
                  <span>{env.toolchain.tools.map(t => `${t.name} ${t.version}`).join(", ")}</span>
                </div>
                <div style={{ fontSize: "0.75rem" }}>
                  <span style={{ color: "#6b7280" }}>Capabilities: </span>
                  <span>{env.capability_bindings.join(", ")}</span>
                </div>
                <div style={{ fontSize: "0.75rem", marginTop: "4px" }}>
                  <span style={{
                    display: "inline-block", padding: "1px 6px", borderRadius: "3px",
                    background: env.status === "active" ? "#10b981" : "#6b7280",
                    color: "white", fontSize: "0.6875rem",
                  }}>
                    {env.status}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
      </div>
    </DesignShell>
  );
}
