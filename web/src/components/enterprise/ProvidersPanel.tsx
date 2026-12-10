/**
 * 模型提供方列表（v3）：数据库优先于 .env，保存后下一次运行生效。
 *
 * 边界：
 * - 密钥不回显：响应只有末四位，编辑时留空表示沿用旧密文；
 * - 端点地址由服务端再过一次出站策略（https/私网/白名单），前端不做地址判断；
 * - 删除默认项不会自动改选，解析回落到 .env，因此列表里明确标注 default；
 * - 删除是不可撤销的配置变更，先让用户二次确认；
 * - 写入门槛与设置页一致：``writable=false`` 时禁用全部按钮。
 */
import { useState, type FormEvent } from "react";

import type { EnterpriseClient, ProviderListV3 } from "../../api/enterprise";
import { useEnterpriseAction, type NotifyFn } from "../../hooks/useEnterpriseAction";
import { Panel } from "../Panel";

interface ProvidersPanelProps {
  client: EnterpriseClient;
  tenant: string;
  data: ProviderListV3;
  onChanged: () => void;
  notify: NotifyFn;
}

export function ProvidersPanel({ client, tenant, data, onChanged, notify }: ProvidersPanelProps) {
  const action = useEnterpriseAction(notify);
  const [providerId, setProviderId] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [makeDefault, setMakeDefault] = useState(false);
  const [enabled, setEnabled] = useState(true);

  const disabled = !data.writable || action.pending;

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const id = providerId.trim().toLowerCase();
    const ok = await action.run(async () => {
      const record = await client.putProvider(tenant, id, {
        base_url: baseUrl.trim(),
        model: model.trim(),
        api_key: apiKey.trim() === "" ? undefined : apiKey.trim(),
        display_name: displayName.trim() === "" ? undefined : displayName.trim(),
        enabled,
        make_default: makeDefault,
      });
      return `Provider saved: ${record.provider_id}`;
    });
    if (ok) {
      setApiKey("");
      onChanged();
    }
  };

  const setDefault = async (id: string) => {
    const ok = await action.run(async () => {
      await client.setDefaultProvider(tenant, id);
      return `Default provider: ${id}`;
    });
    if (ok) {
      onChanged();
    }
  };

  const remove = async (id: string) => {
    if (
      !window.confirm(
        `Delete provider ${id}? Runs fall back to .env until another provider is made default.`,
      )
    ) {
      return;
    }
    const ok = await action.run(async () => {
      const result = await client.deleteProvider(tenant, id);
      return `Provider ${result.detail}: ${id}`;
    });
    if (ok) {
      onChanged();
    }
  };

  return (
    <Panel
      title="Model providers"
      hint="Database rows win over .env for base URL, model and key; replay never reads this table."
    >
      {data.items.length === 0 ? (
        <p className="muted">
          No provider rows. Runs fall back to the deployment <code>.env</code> values.
        </p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Provider</th>
              <th>Endpoint</th>
              <th>Model</th>
              <th>Revision</th>
              <th>Key</th>
              <th>State</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => (
              <tr key={item.provider_id}>
                <td>
                  <strong>{item.provider_id}</strong>
                  {item.display_name ? <div className="muted">{item.display_name}</div> : null}
                </td>
                <td className="mono">{item.base_url}</td>
                <td className="mono">{item.model}</td>
                <td className="mono">{item.revision}</td>
                <td className="mono">{item.api_key_hint || "not set"}</td>
                <td>
                  {item.is_default ? "default" : "idle"} · {item.enabled ? "enabled" : "disabled"}
                </td>
                <td>
                  <button
                    type="button"
                    className="button"
                    disabled={disabled || item.is_default || !item.enabled}
                    onClick={() => void setDefault(item.provider_id)}
                  >
                    Set default
                  </button>
                  <button
                    type="button"
                    className="button"
                    disabled={disabled}
                    onClick={() => void remove(item.provider_id)}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <form className="stack token-form" onSubmit={onSubmit}>
        <label>
          Provider id
          <input
            value={providerId}
            disabled={disabled}
            placeholder="qwen"
            spellCheck={false}
            onChange={(event) => setProviderId(event.target.value)}
          />
        </label>
        <label>
          Display name
          <input
            value={displayName}
            disabled={disabled}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        <label>
          Base URL
          <input
            value={baseUrl}
            disabled={disabled}
            placeholder="https://api.example.com/v1"
            spellCheck={false}
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </label>
        <label>
          Model
          <input
            value={model}
            disabled={disabled}
            spellCheck={false}
            onChange={(event) => setModel(event.target.value)}
          />
        </label>
        <label>
          API key
          <input
            type="password"
            autoComplete="off"
            value={apiKey}
            disabled={disabled}
            placeholder="leave empty to keep the stored key"
            onChange={(event) => setApiKey(event.target.value)}
          />
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={enabled}
            disabled={disabled}
            onChange={(event) => setEnabled(event.target.checked)}
          />
          Enabled
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={makeDefault}
            disabled={disabled}
            onChange={(event) => setMakeDefault(event.target.checked)}
          />
          Make default
        </label>
        <button type="submit" className="button" disabled={disabled}>
          Save provider
        </button>
        <p className="muted">
          Saving an existing id overwrites it and bumps its revision. Keys are stored encrypted and
          never returned by the API. The server re-applies the outbound policy on every save and
          resolves the hostname again before each call, so a later DNS change is re-checked.
        </p>
      </form>
    </Panel>
  );
}
