/**
 * 双语支持（中文/英文）：简单上下文 + 翻译字典。
 *
 * 设计原则：
 * - 默认跟随浏览器语言，用户可手动切换
 * - 翻译键用英文，值按语言返回对应文本
 * - 组件用 useT() 获取翻译函数 t(key)
 */
import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

type Lang = "en" | "zh";

interface I18nContextValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  t: (key: string) => string;
}

const I18nContext = createContext<I18nContextValue | null>(null);

/** 翻译字典：键 → [英文, 中文] */
const translations: Record<string, [string, string]> = {
  // 通用
  "common.loading": ["Loading…", "加载中…"],
  "common.save": ["Save", "保存"],
  "common.cancel": ["Cancel", "取消"],
  "common.create": ["Create", "创建"],
  "common.delete": ["Delete", "删除"],
  "common.edit": ["Edit", "编辑"],
  "common.close": ["Close", "关闭"],
  "common.back": ["Back", "返回"],
  "common.next": ["Next", "下一步"],
  "common.submit": ["Submit", "提交"],
  "common.refresh": ["Refresh", "刷新"],
  "common.error": ["Error", "错误"],
  "common.success": ["Success", "成功"],
  "common.yes": ["Yes", "是"],
  "common.no": ["No", "否"],
  "common.open": ["Open", "打开"],

  // 导航
  "nav.design": ["Design", "设计"],
  "nav.verification": ["Verification", "验证"],
  "nav.settings": ["Settings", "设置"],
  "nav.workspace": ["Workspace", "工作区"],
  "nav.projects": ["Projects", "项目"],
  "nav.designs": ["Designs", "设计"],
  "nav.runs": ["Runs", "运行"],
  "nav.reports": ["Reports", "报告"],
  "nav.simulators": ["Simulators", "仿真器"],
  "nav.edaTools": ["EDA Tools", "EDA 工具"],
  "nav.loginSso": ["Login / SSO", "登录 / SSO"],
  "nav.aiModels": ["AI Models", "AI 模型"],
  "nav.accessControl": ["Access Control", "访问控制"],
  "nav.noWorkspace": ["No workspace selected", "未选择工作区"],

  // Design Shell
  "design.overview": ["Overview", "概览"],
  "design.blockDiagram": ["Block Diagram", "模块图"],
  "design.files": ["Files", "文件"],
  "design.revisions": ["Revisions", "版本"],
  "design.tasks": ["Tasks", "任务"],
  "design.runs": ["Runs", "运行"],
  "design.reports": ["Reports", "报告"],
  "design.implementation": ["Implementation", "实现"],
  "design.backToDesigns": ["← Designs", "← 设计列表"],

  // Projects Page
  "projects.title": ["Projects", "项目"],
  "projects.eyebrow": ["Your work", "你的工作"],
  "projects.subtitle": ["Select a project to manage designs, run verification, and review results.", "选择项目以管理设计、运行验证并查看结果。"],
  "projects.newProject": ["New project", "新建项目"],
  "projects.loading": ["Loading your projects…", "正在加载项目…"],
  "projects.empty.title": ["Welcome to ChipDesign", "欢迎使用 ChipDesign"],
  "projects.empty.subtitle": ["You don't have any projects yet. Create your first project to start designing and verifying RTL.", "你还没有任何项目。创建第一个项目开始设计和验证 RTL。"],
  "projects.empty.createFirst": ["Create your first project", "创建第一个项目"],
  "projects.empty.contactAdmin": ["Contact your administrator to get access to a project.", "请联系管理员获取项目访问权限。"],
  "projects.create.title": ["Create a new project", "创建新项目"],
  "projects.create.subtitle": ["A project groups related designs and verification work under one tenant.", "项目将相关设计和验证工作归集到一个租户下。"],
  "projects.create.tenant": ["Tenant", "租户"],
  "projects.create.tenantPlaceholder": ["e.g. acme", "例如 acme"],
  "projects.create.projectKey": ["Project key", "项目标识"],
  "projects.create.projectKeyPlaceholder": ["e.g. fifo-design", "例如 fifo-design"],
  "projects.create.displayName": ["Display name", "显示名称"],
  "projects.create.displayNamePlaceholder": ["e.g. FIFO Design Project", "例如 FIFO 设计项目"],
  "projects.create.submit": ["Create project", "创建项目"],
  "projects.create.creating": ["Creating…", "创建中…"],
  "projects.create.success": ["Project {name} created successfully.", "项目 {name} 创建成功。"],
  "projects.card.workspaces": ["{count} workspaces", "{count} 个工作区"],
  "projects.card.openProject": ["Open project", "打开项目"],

  // Migration Notice
  "migration.eyebrow": ["Page moved", "页面已迁移"],
  "migration.title": ["This page has a new home", "此页面已移至新位置"],
  "migration.subtitle": ["The address {path} is no longer available here. You can find everything you need from your project workspace — designs, verification runs and reports are all in one place now.", "地址 {path} 在此不再可用。你可以从项目工作区找到所需的一切——设计、验证运行和报告都在一个地方。"],
  "migration.goToProjects": ["Go to Projects", "前往项目"],

  // Settings
  "settings.title": ["Settings", "设置"],
  "settings.simulators.title": ["Simulators", "仿真器"],
  "settings.edaTools.title": ["EDA Tools", "EDA 工具"],
  "settings.loginSso.title": ["Login / SSO", "登录 / SSO"],
  "settings.accessControl.title": ["Access Control", "访问控制"],
  "settings.aiModels.title": ["AI Models", "AI 模型"],

  // Implementation Canvas
  "impl.eyebrow": ["Implementation", "实现"],
  "impl.title": ["Implementation Flows", "实现流程"],
  "impl.subtitle": ["FPGA and ASIC implementation flows with tool binding and stage dependencies.", "FPGA 和 ASIC 实现流程，包含工具绑定和阶段依赖。"],
  "impl.filterAll": ["All", "全部"],
  "impl.noFlows": ["No implementation flows available.", "没有可用的实现流程。"],
  "impl.loading": ["Loading implementation flows…", "正在加载实现流程…"],
  "impl.environments": ["Execution Environments", "执行环境"],
  "impl.legend": ["Stage Status Legend", "阶段状态图例"],

  // ORFS 后端运行（Phase 12，演示级：signoff 恒为 false）
  "impl.orfs.title": ["ORFS Backend Run", "ORFS 后端运行"],
  "impl.orfs.subtitle": [
    "Run the committed RTL through the 6-stage ORFS flow (synth → floorplan → place → cts → route → finish). Demo chain, not signoff.",
    "把已提交的 RTL 送进 ORFS 六阶段流程（synth → floorplan → place → cts → route → finish）。演示链路，非签核。",
  ],
  "impl.orfs.revision": ["Design revision", "设计版本"],
  "impl.orfs.noRevisions": ["No committed revision", "尚无已提交版本"],
  "impl.orfs.rtlFile": ["RTL file", "RTL 文件"],
  "impl.orfs.noFiles": ["No source file", "无源文件"],
  "impl.orfs.top": ["Top module", "顶层模块"],
  "impl.orfs.platform": ["Platform", "工艺平台"],
  "impl.orfs.clockPort": ["Clock port", "时钟端口"],
  "impl.orfs.clockPeriod": ["Clock period (ns)", "时钟周期 (ns)"],
  "impl.orfs.utilization": ["Core utilization (%)", "核心利用率 (%)"],
  "impl.orfs.submit": ["Run ORFS", "运行 ORFS"],
  "impl.orfs.submitting": ["Submitting…", "提交中…"],
  "impl.orfs.readonly": ["Your role cannot start backend runs.", "当前角色不能发起后端运行。"],
  "impl.orfs.emptyRtl": ["The selected file has no content; nothing was submitted.", "所选文件没有正文，未发起提交。"],
  "impl.orfs.history": ["Recent runs", "最近运行"],
  "impl.orfs.noRuns": ["No ORFS run in this workspace yet.", "该工作区还没有 ORFS 运行记录。"],
  "impl.orfs.pickRun": ["Select a run to see its report.", "选择一个运行以查看报告。"],
  "impl.orfs.status": ["Status", "状态"],
  "impl.orfs.waiting": ["Waiting for the tool report; no PPA numbers until the flow produces 6_report.json.",
    "正在等待工具报告；flow 产出 6_report.json 之前没有任何 PPA 数字。"],
  "impl.orfs.noReport": ["This run produced no report; see the reason above.",
    "该运行没有产出报告，原因见上。"],
  "impl.orfs.scope": ["Scope & caveats", "口径与限制"],
  "impl.orfs.caveatSignoff": ["signoff: false — open-source chain demo, no DRC/LVS/IR/EM/multi-corner signoff.",
    "signoff: false —— 开源链路演示，未做 DRC/LVS/IR/EM/多 corner 签核。"],
  "impl.orfs.caveatSim": ["simulation_pass: false — a backend pass never substitutes for real simulation evidence.",
    "simulation_pass: false —— 后端通过不替代真实仿真证据。"],
  "impl.orfs.caveatTiming": ["Timing scope", "时序口径"],
  "impl.orfs.caveatDrc": ["DRC scope", "DRC 口径"],
  "impl.orfs.artifacts": ["Archived artifacts", "归档产物数"],

  // Design Overview 页
  "overview.eyebrow": ["Design overview", "设计概览"],
  "overview.title": ["Design overview", "设计概览"],
  "overview.loadError": ["The design could not be read, so none of its sections are shown.", "无法读取设计，因此不显示任何部分。"],
  "overview.loading": ["Loading design…", "正在加载设计…"],
  "overview.noDescription": ["No description.", "无描述。"],
  "overview.attributes": ["Design attributes", "设计属性"],
  "overview.currentRevision": ["Current revision", "当前版本"],
  "overview.loadingRevision": ["Loading the current revision…", "正在加载当前版本…"],
  "overview.noRevision": ["No committed revision yet. Commit the current drafts to create one.", "尚无已提交版本。提交当前草稿以创建版本。"],
  "overview.revisionNote": ["Only the current revision is shown here.", "此处仅显示当前版本。"],
  "overview.openHistory": ["Open the full revision history", "打开完整版本历史"],
  "overview.filesTitle": ["Files in the source draft", "源码草稿中的文件"],
  "overview.loadingDrafts": ["Loading drafts…", "正在加载草稿…"],
  "overview.noFiles": ["The source draft has no file yet.", "源码草稿尚无文件。"],
  "overview.filesNote": ["This table is a read-only summary.", "此表为只读摘要。"],
  "overview.openEditor": ["Open the file editor", "打开文件编辑器"],
  "overview.actions": ["Actions", "操作"],
  "overview.readonly": ["Your role can read this design but cannot change it.", "你的角色只能读取此设计，不能修改。"],
  "overview.commit": ["Commit the current drafts as a revision", "将当前草稿提交为版本"],
  "overview.export": ["Export the current revision as ZIP", "导出当前版本为 ZIP"],
  "overview.archive": ["Archive this design", "归档此设计"],
  "overview.restore": ["Restore this design", "恢复此设计"],
  "overview.stale": ["This design or its drafts changed since they were read. Reload and retry.", "设计或草稿在你读取后被修改。请重新加载并重试。"],
  "overview.committed": ["Committed revision", "已提交版本"],
  "overview.alreadyExisted": ["already existed for this content; nothing new was created.", "对此内容已存在；未创建新内容。"],
  "overview.archived": ["Design archived.", "设计已归档。"],
  "overview.restored": ["Design restored.", "设计已恢复。"],
  "overview.openCanvas": ["Open the structure canvas", "打开结构画布"],
  "overview.openLegacyCanvas": ["Open the Canvas editor", "打开画布编辑器"],

  // ORFS PPA 指标行标签
  "ppa.instance_area": ["Instance area", "实例面积"],
  "ppa.core_area": ["Core area", "核心面积"],
  "ppa.die_area": ["Die area", "芯片面积"],
  "ppa.utilization": ["Utilization", "利用率"],
  "ppa.std_cells": ["Std cells", "标准单元"],
  "ppa.instances": ["Instances (incl. filler)", "实例数（含填充）"],
  "ppa.sequential": ["Sequential cells", "时序单元"],
  "ppa.setup_ws": ["Setup WS", "建立余量 WS"],
  "ppa.setup_tns": ["Setup TNS", "建立总负 slack"],
  "ppa.hold_ws": ["Hold WS", "保持余量 WS"],
  "ppa.hold_tns": ["Hold TNS", "保持总负 slack"],
  "ppa.fmax": ["fmax", "最高频率"],
  "ppa.total_power": ["Total power", "总功耗"],
  "ppa.internal": ["Internal", "内部功耗"],
  "ppa.switching": ["Switching", "翻转功耗"],
  "ppa.leakage": ["Leakage", "漏电功耗"],
  "ppa.route_drc": ["Route DRC violations", "布线 DRC 违规"],
  "ppa.setup_violations": ["Setup violations", "建立违规"],
  "ppa.hold_violations": ["Hold violations", "保持违规"],
  "ppa.flow_errors": ["Flow errors", "流程错误"],
  "ppa.flow_warnings": ["Flow warnings", "流程警告"],

  // ORFS PPA 分组名
  "ppa.group.area": ["Area", "面积"],
  "ppa.group.cells": ["Cell count", "单元数"],
  "ppa.group.timing": ["Timing", "时序"],
  "ppa.group.power": ["Power", "功耗"],
  "ppa.group.checks": ["DRC / DRV / Flow", "DRC / DRV / 流程"],

  // ORFS isolation 状态
  "orfs.isolation.pending": ["pending", "等待中"],
  "orfs.isolation.docker": ["docker", "Docker 隔离"],
  "orfs.isolation.none": ["none", "无隔离"],
};

const LANG_KEY = "cda.i18n.lang";

function readStoredLang(): Lang | null {
  try {
    const raw = typeof window !== "undefined" ? window.localStorage.getItem(LANG_KEY) : null;
    return raw === "en" || raw === "zh" ? raw : null;
  } catch {
    return null;
  }
}

function detectLang(): Lang {
  // 用户已持久化的选择优先；否则跟随浏览器语言。
  const stored = readStoredLang();
  if (stored) return stored;
  if (typeof navigator === "undefined") return "en";
  const lang = navigator.language || "en";
  return lang.startsWith("zh") ? "zh" : "en";
}

function translate(key: string, lang: Lang): string {
  const entry = translations[key];
  if (!entry) return key;
  return entry[lang === "zh" ? 1 : 0];
}

export function I18nProvider({ children, initialLang }: { children: ReactNode; initialLang?: Lang }) {
  const [lang, setLangState] = useState<Lang>(initialLang ?? detectLang());

  /** 切换语言时同步写 localStorage；写失败（隐私模式/配额满）不静默假装已记住。 */
  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(LANG_KEY, next);
    } catch {
      // 配额满或隐私模式：语言仍在本会话内生效，只是不持久化。
    }
  }, []);

  const t = useCallback(
    (key: string) => translate(key, lang),
    [lang],
  );

  const value = useMemo(() => ({ lang, setLang, t }), [lang, setLang, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const ctx = useContext(I18nContext);
  if (!ctx) throw new Error("useI18n must be used within I18nProvider");
  return ctx;
}

/** 快捷翻译钩：只返回 t 函数 */
export function useT() {
  return useI18n().t;
}

/** 带参数的翻译：替换 {key} 占位符 */
export function useTf() {
  const t = useT();
  return useCallback(
    (key: string, params: Record<string, string | number>) => {
      let result = t(key);
      for (const [k, v] of Object.entries(params)) {
        result = result.replace(`{${k}}`, String(v));
      }
      return result;
    },
    [t],
  );
}
