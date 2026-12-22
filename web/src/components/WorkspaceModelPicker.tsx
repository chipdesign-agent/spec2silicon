import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import type { EnterpriseClient, ModelOption, ModelSelection, SpaceRefV3 } from "../api/enterprise";
import { ApiError } from "../api/shared";
import { useAbortableLoad } from "../hooks/useAbortableLoad";
import { useI18n } from "../i18n/I18nContext";
import "./WorkspaceModelPicker.css";

type Choice = ModelOption & { source: "personal" | "organization" };

interface ModelPickerState {
  selected: string;
  selectedLabel: string;
  choices: Choice[];
  loading: boolean;
  error: unknown;
  open: () => void;
  retry: () => void;
  select: (value: string) => void;
}

const ModelPickerContext = createContext<ModelPickerState | null>(null);

export function WorkspaceModelProvider({ client, scope, onSelect, children }: {
  client: EnterpriseClient;
  scope: SpaceRefV3;
  onSelect: (selection: ModelSelection) => void;
  children: ReactNode;
}) {
  const [activated, setActivated] = useState(false);
  const [selected, setSelected] = useState("default");
  const [selectedLabel, setSelectedLabel] = useState("");
  const options = useAbortableLoad((signal) => activated
    ? client.modelOptions(scope, signal)
    : Promise.resolve({ personal: [], organization: [] }), [client, scope, activated]);
  const choices = useMemo<Choice[]>(() => [
    ...(options.data?.personal ?? []).map((item) => ({ ...item, source: "personal" as const })),
    ...(options.data?.organization ?? []).map((item) => ({ ...item, source: "organization" as const })),
  ], [options.data]);

  const value = useMemo<ModelPickerState>(() => ({
    selected, selectedLabel, choices, loading: activated && options.loading, error: options.error,
    open: () => { if (!activated) setActivated(true); },
    retry: options.refresh,
    select: (next) => {
      if (next === "default") {
        onSelect({ source: "personal_default" });
        setSelected("default");
        setSelectedLabel("");
        return;
      }
      const item = choices.find((choice) => `${choice.source}:${choice.connection_id}` === next);
      if (!item) return;
      onSelect({ source: item.source, connection_id: item.connection_id });
      setSelected(next);
      setSelectedLabel(item.display_name || item.model);
    },
  }), [activated, choices, onSelect, options.error, options.loading, options.refresh, selected, selectedLabel]);

  return <ModelPickerContext.Provider value={value}>{children}</ModelPickerContext.Provider>;
}

/** The picker is only shown inside a workspace with a model binding. */
export function WorkspaceModelPicker() {
  const model = useContext(ModelPickerContext);
  return model ? <ActiveWorkspaceModelPicker model={model} /> : null;
}

function ActiveWorkspaceModelPicker({ model }: { model: ModelPickerState }) {
  const { lang } = useI18n();
  const [opened, setOpened] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!opened) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpened(false);
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [opened]);
  const zh = lang === "zh";
  const unconfigured = model.error instanceof ApiError && model.error.status === 404;
  const label = model.selected === "default"
    ? (unconfigured ? (zh ? "未配置" : "Not configured") : (zh ? "个人默认" : "My default"))
    : model.selectedLabel || (zh ? "指定模型" : "Selected model");
  const currentAvailable = model.choices.some((choice) => `${choice.source}:${choice.connection_id}` === model.selected);
  return <div className="workspace-model-picker" ref={root}>
    <button type="button" className="workspace-model-trigger" aria-label={zh ? `AI 模型：${label}` : `AI model: ${label}`}
      aria-expanded={opened} aria-haspopup="true" onClick={() => { if (!opened) model.open(); setOpened(!opened); }}>
      <span className="workspace-model-trigger-key">{zh ? "模型" : "Model"}</span>
      <span className="workspace-model-trigger-value" title={label}>{label}</span>
      <span aria-hidden="true" className="workspace-model-chevron">⌄</span>
    </button>
    {opened ? <div className="workspace-model-menu" onKeyDown={(event) => { if (event.key === "Escape") { event.stopPropagation(); setOpened(false); } }}>
      <div className="workspace-model-menu-heading">{zh ? "用于接下来的 AI 请求" : "For upcoming AI requests"}</div>
      {!unconfigured ? <button type="button" className="workspace-model-option" aria-pressed={model.selected === "default"}
        onClick={() => { model.select("default"); setOpened(false); }}>
        <span>{zh ? "个人默认模型" : "My default model"}</span><span aria-hidden="true">{model.selected === "default" ? "✓" : ""}</span>
      </button> : null}
      {model.choices.map((choice) => {
        const key = `${choice.source}:${choice.connection_id}`;
        return <button type="button" key={key} className="workspace-model-option" aria-pressed={model.selected === key}
          onClick={() => { model.select(key); setOpened(false); }}>
          <span className="workspace-model-option-body"><strong>{choice.display_name || choice.model}</strong>
            <small>{choice.source === "organization" ? (zh ? "组织" : "Organization") : (zh ? "个人" : "Personal")} · {choice.model}</small></span>
          <span aria-hidden="true">{model.selected === key ? "✓" : ""}</span>
        </button>;
      })}
      {model.selected !== "default" && !currentAvailable && !model.error && !model.loading ? <p className="workspace-model-note" role="status">
        {zh ? "当前选择暂不可用；请重新选择模型。" : "This selection is unavailable. Choose another model."}
      </p> : null}
      {model.loading ? <p className="workspace-model-note" role="status">{zh ? "正在加载模型…" : "Loading models…"}</p> : null}
      {unconfigured ? <p className="workspace-model-note" role="status">
        {zh ? "此空间尚未配置 AI 模型服务。" : "AI models are not configured for this workspace."}
      </p> : model.error ? <div className="workspace-model-note" role="status">
        {zh ? "暂时无法加载模型列表。" : "Model list unavailable."}{" "}
        <button type="button" className="workspace-model-link" onClick={model.retry}>{zh ? "重试" : "Retry"}</button>
      </div> : null}
      <Link className="workspace-model-settings" to="/settings/model" onClick={() => setOpened(false)}>
        {zh ? "管理模型连接" : "Manage model connections"}
      </Link>
    </div> : null}
  </div>;
}
