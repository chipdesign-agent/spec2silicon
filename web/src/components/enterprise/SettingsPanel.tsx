/**
 * 设置分区（v3）：按服务端目录分组渲染当前值，并按 kind 提交。
 *
 * 边界：
 * - 可写性只看响应里的 ``writable``（鉴权关闭时为 false），不在前端复制角色判断；
 * - 敏感项没有明文：只显示末四位 hint，输入框留空表示"沿用旧值"；
 * - 清除会立即删掉存储值（包括密文），先让用户二次确认；
 * - 保存后由父组件整体刷新，不在这里猜测合并结果；
 * - 目录里没有的键不渲染，前端不能自造设置项。
 */
import { useMemo, useState, type FormEvent } from "react";

import type {
  SettingSpecV3,
  SettingValueV3,
  SettingViewV3,
  SettingsListV3,
} from "../../api/enterprise";
import { Panel } from "../Panel";

export const SECTION_TITLES: Record<SettingSpecV3["section"], string> = {
  connection: "My connection",
  llm: "Model",
  backend: "Execution backend",
  resources: "Resource profile",
  tokens: "Users and tokens",
  identity: "Identity / OIDC",
};

export const SECTION_HINTS: Record<SettingSpecV3["section"], string> = {
  connection: "Only your own row: the server takes the owner from the session, not from this form.",
  llm: "Tenant-wide defaults; the database provider list below wins over environment values.",
  backend: "Container image and isolation for real simulation runs.",
  resources: "Presets are capped by the server-side limits; this page cannot raise them.",
  tokens: "Quotas for issued service tokens, including the recovery window.",
  identity: "OIDC identity provider configuration; use the connection test to verify reachability.",
};

interface SettingRowProps {
  spec: SettingSpecV3;
  current: SettingViewV3 | undefined;
  writable: boolean;
  busy: boolean;
  onSave: (key: string, value: SettingValueV3) => Promise<void>;
  onClear: (key: string) => Promise<void>;
}

function displayValue(spec: SettingSpecV3, current: SettingViewV3 | undefined): string {
  if (current === undefined) {
    return "not set";
  }
  if (current.is_secret) {
    return current.hint === "" ? "not set" : `••••${current.hint.replace(/^•+/, "")}`;
  }
  if (current.value === null) {
    return "not set";
  }
  if (spec.kind === "bool") {
    return current.value ? "enabled" : "disabled";
  }
  return String(current.value);
}

function SettingRow({ spec, current, writable, busy, onSave, onClear }: SettingRowProps) {
  const initial = spec.kind === "bool" ? "" : current?.is_secret ? "" : String(current?.value ?? "");
  const [draft, setDraft] = useState(initial);
  const [choice, setChoice] = useState(String(current?.value ?? spec.choices[0] ?? ""));
  const [flag, setFlag] = useState(String(current?.value ?? true));

  const disabled = !writable || busy;
  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (spec.kind === "bool") {
      await onSave(spec.key, flag === "true");
      return;
    }
    if (spec.choices.length > 0) {
      await onSave(spec.key, choice);
      return;
    }
    if (spec.kind === "int") {
      const parsed = Number.parseInt(draft, 10);
      if (Number.isNaN(parsed)) {
        return;
      }
      await onSave(spec.key, parsed);
      return;
    }
    const text = draft.trim();
    if (text === "" && !current?.is_secret) {
      return;
    }
    await onSave(spec.key, text);
  };

  return (
    <form className="setting-row" onSubmit={onSubmit}>
      <div className="setting-row-head">
        <strong>{spec.title}</strong>
        <span className="muted mono">{spec.key}</span>
      </div>
      <p className="muted">{spec.description}</p>
      <div className="setting-row-controls">
        {spec.kind === "bool" ? (
          <select
            aria-label={spec.title}
            value={flag}
            disabled={disabled}
            onChange={(event) => setFlag(event.target.value)}
          >
            <option value="true">enabled</option>
            <option value="false">disabled</option>
          </select>
        ) : spec.choices.length > 0 ? (
          <select
            aria-label={spec.title}
            value={choice}
            disabled={disabled}
            onChange={(event) => setChoice(event.target.value)}
          >
            {spec.choices.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        ) : (
          <input
            aria-label={spec.title}
            type={spec.secret ? "password" : spec.kind === "int" ? "number" : "text"}
            autoComplete="off"
            spellCheck={false}
            min={spec.min_value ?? undefined}
            max={spec.max_value ?? undefined}
            maxLength={spec.kind === "int" ? undefined : spec.max_length}
            placeholder={
              spec.secret && current?.is_secret
                ? "leave empty to keep the stored key"
                : displayValue(spec, current)
            }
            value={draft}
            disabled={disabled}
            onChange={(event) => setDraft(event.target.value)}
          />
        )}
        <button type="submit" className="button" disabled={disabled}>
          Save
        </button>
        <button
          type="button"
          className="button"
          disabled={disabled || current === undefined}
          onClick={() => {
            if (!window.confirm(`Clear ${spec.title}? The stored value is removed immediately.`)) {
              return;
            }
            void onClear(spec.key);
          }}
        >
          Clear
        </button>
      </div>
      <p className="muted">
        {spec.secret
          ? `stored: ${displayValue(spec, current)}${current ? ` (revision ${current.revision})` : ""}`
          : `current: ${displayValue(spec, current)}`}
      </p>
    </form>
  );
}

interface SettingsSectionProps {
  data: SettingsListV3;
  section: SettingSpecV3["section"];
  busy: boolean;
  onSave: (key: string, value: SettingValueV3) => Promise<void>;
  onClear: (key: string) => Promise<void>;
}

export function SettingsSection({ data, section, busy, onSave, onClear }: SettingsSectionProps) {
  const specs = useMemo(
    () => data.catalog.filter((spec) => spec.section === section),
    [data.catalog, section],
  );
  const values = useMemo(() => {
    const map = new Map<string, SettingViewV3>();
    for (const item of data.items) {
      map.set(item.key, item);
    }
    return map;
  }, [data.items]);

  if (specs.length === 0) {
    return null;
  }

  return (
    <Panel title={SECTION_TITLES[section]} hint={SECTION_HINTS[section]}>
      <div className="stack">
        {specs.map((spec) => (
          <SettingRow
            key={spec.key}
            spec={spec}
            current={values.get(spec.key)}
            writable={data.writable}
            busy={busy}
            onSave={onSave}
            onClear={onClear}
          />
        ))}
      </div>
    </Panel>
  );
}
