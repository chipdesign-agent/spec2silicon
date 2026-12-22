/**
 * 工作台（任务提交工作区）的纯派生逻辑。
 *
 * 为什么单独成模块而不是写在组件里：
 * - 「这个 profile 到底跑哪些 EDA 动作」必须由阶段清单推导，不能凭前端猜；
 *   推导规则集中在这里才能被单元测试钉住，组件只负责呈现。
 * - 不 import 任何客户端/网络代码，便于在无 DOM 环境下直接断言。
 *
 * 诚实口径：本模块只对**服务端返回的** profile 做分类。服务端没给出的流程
 * （Vivado、DC/PrimeTime 之类）不会在这里凭空出现——工具没装、镜像没配时
 * 目录本身就是空的，界面上就是「没有可提交的流程」。
 */

/** 阶段 kind → 工作台用途；多个物理实现阶段归到同一个 backend 用途。 */
export type WorkbenchPurpose =
  | "lint"
  | "simulation"
  | "formal"
  | "coverage"
  | "mutation"
  | "synthesis"
  | "netlist"
  | "backend";

/** 前端验证与物理实现两组：抽屉按这两组分区，不把八种动作平铺成一排按钮。 */
export type WorkbenchGroup = "verify" | "implement";

export interface ProfileStageLike {
  stages: readonly { stage_id: string; kind: string }[];
}

/** kind → 用途映射表（键取自 app/workflow/unified/models.py 的 StageKind）。 */
const PURPOSE_BY_KIND: Record<string, WorkbenchPurpose> = {
  lint: "lint",
  simulation: "simulation",
  formal: "formal",
  coverage: "coverage",
  mutation: "mutation",
  synthesis: "synthesis",
  netlist: "netlist",
  schematic: "netlist",
  openroad: "backend",
  demo_backend: "backend",
  floorplan: "backend",
  placement: "backend",
  cts: "backend",
  routing: "backend",
  sta: "backend",
  drc: "backend",
  lvs: "backend",
  ppa: "backend",
  bitstream: "backend",
};

export const PURPOSE_LABEL_KEYS: Record<WorkbenchPurpose, string> = {
  lint: "purpose.lint",
  simulation: "purpose.simulation",
  formal: "purpose.formal",
  coverage: "purpose.coverage",
  mutation: "purpose.mutation",
  synthesis: "purpose.synthesis",
  netlist: "purpose.netlist",
  backend: "purpose.backend",
};

/** 分区归属：含综合/网表/后端任一用途即属物理实现，否则属前端验证。 */
const IMPLEMENT_PURPOSES: readonly WorkbenchPurpose[] = ["synthesis", "netlist", "backend"];

/** 未识别的 kind 不猜用途，返回 null 由调用方原样列出，避免静默吞掉信息。 */
export function purposeForKind(kind: string): WorkbenchPurpose | null {
  return PURPOSE_BY_KIND[kind] ?? null;
}

/** 按阶段清单出现顺序去重，保持服务端 DAG 的可读顺序。 */
export function profilePurposes(profile: ProfileStageLike): WorkbenchPurpose[] {
  const seen = new Set<WorkbenchPurpose>();
  for (const stage of profile.stages) {
    const purpose = purposeForKind(stage.kind);
    if (purpose !== null) seen.add(purpose);
  }
  return [...seen];
}

export function profileGroup(profile: ProfileStageLike): WorkbenchGroup {
  const purposes = profilePurposes(profile);
  return IMPLEMENT_PURPOSES.some((purpose) => purposes.includes(purpose)) ? "implement" : "verify";
}

export interface WorkbenchCatalog<T extends ProfileStageLike = ProfileStageLike> {
  verify: T[];
  implement: T[];
  /** 阶段清单里有服务端未登记的 kind：界面要如实说明，不假装它不存在。 */
  unknownKinds: string[];
}

/** 泛型只为保留调用方传入的 profile 具体类型（组件还要读 workflow_id / version）。 */
export function classifyProfiles<T extends ProfileStageLike>(profiles: readonly T[]): WorkbenchCatalog<T> {
  const catalog: WorkbenchCatalog<T> = { verify: [], implement: [], unknownKinds: [] };
  const unknown = new Set<string>();
  for (const profile of profiles) {
    catalog[profileGroup(profile)].push(profile);
    for (const stage of profile.stages) {
      if (purposeForKind(stage.kind) === null) unknown.add(stage.kind);
    }
  }
  return { ...catalog, unknownKinds: [...unknown] };
}

/** profile 的稳定键，与服务端 `workflow_id@version` 口径一致。 */
export function profileKey(profile: { workflow_id: string; version: number }): string {
  return `${profile.workflow_id}@${profile.version}`;
}

/**
 * 提交前置条件：没有已提交版本就无法运行（Run 绑定的是不可变 Revision）。
 * 返回空串表示可以提交，否则返回 i18n 键，让界面说明「为什么点不动」。
 */
export function submissionBlocker(input: {
  designId: string;
  revisionId: string;
  loadingDesigns: boolean;
  loadingRevisions: boolean;
}): string {
  if (!input.designId) return "workbench.blocker.noDesign";
  if (input.loadingDesigns || input.loadingRevisions) return "workbench.blocker.loading";
  if (!input.revisionId) return "workbench.blocker.noRevision";
  return "";
}
