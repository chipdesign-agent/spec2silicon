/**
 * 画布 AI 建议面板：选中块后向 /v2/canvas/advice 提问。
 *
 * 诚实边界：
 * - 建议只是模型输出，不是仿真/lint/形式结论；服务端响应自带 disclaimer；
 * - 服务端没配置模型时返回 503，这里只显示"不可用"，绝不本地编一段建议；
 * - 失败时友好文案在前，技术细节折叠在 <details> 里。
 */
import { useEffect, useRef, useState } from "react";

import { ApiError, type ApiClient } from "../../api/client";
import type { CanvasAdvice, CanvasAdviceRequest } from "../../api/types";
import { errorMessage } from "../../lib/errors";
import type { DesignGraph, DesignModule } from "../../lib/rtlDesign";

interface AdvicePanelProps {
  client: ApiClient;
  graph: DesignGraph;
  module: DesignModule | null;
}

const PRESETS: readonly { label: string; question: string }[] = [
  {
    label: "Review widths",
    question: "Check this block's ports and connected nets for width mismatches or undriven inputs.",
  },
  {
    label: "Check reset handling",
    question:
      "Compare this block with the registered reset strategy and point out missing or ambiguous reset behaviour.",
  },
  {
    label: "Suggest timing improvements",
    question:
      "Suggest timing improvements for this block based on the shown wiring. Do not invent timing numbers.",
  },
  {
    label: "Explain this block",
    question: "Explain what this block is responsible for and how it connects to its neighbours.",
  },
];

const MAX_QUESTION = 2000;

function friendlyFailure(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 503 || error.code === "LLM_UNAVAILABLE") {
      return "AI advice is unavailable: this server has no model configured, so nothing was generated.";
    }
    if (error.code === "API_UPGRADE_REQUIRED") {
      return "This server does not expose the advice endpoint yet. Nothing was generated locally.";
    }
    if (error.status === 502) {
      return "The model response did not pass validation and was discarded. Nothing was kept.";
    }
    if (error.status === 422) {
      return "The server rejected this request. Check the diagram size and the question length.";
    }
    if (error.status === 401) {
      return "The API requires a valid Bearer token before advice can be requested.";
    }
  }
  return "AI advice failed. Nothing was generated.";
}

function severityTone(severity: string): string {
  if (severity === "error") {
    return "bad";
  }
  return severity === "warning" ? "warn" : "info";
}

export function AdvicePanel({ client, graph, module }: AdvicePanelProps) {
  const [question, setQuestion] = useState(PRESETS[0]?.question ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [advice, setAdvice] = useState<CanvasAdvice | null>(null);
  const sequence = useRef(0);

  useEffect(() => {
    // 换选中块后旧建议不再适用；取消进行中的请求结果。
    sequence.current += 1;
    setAdvice(null);
    setError(null);
    setBusy(false);
  }, [module?.id]);

  if (module === null) {
    return (
      <div className="designer-inspector">
        <p className="designer-section-title">AI advice</p>
        <p className="muted">
          Select a block to ask the model about its ports, wiring and the registered specification.
        </p>
        <p className="muted designer-note">
          Advice is model output only. It is never a simulation, lint or formal result.
        </p>
      </div>
    );
  }

  const trimmed = question.trim();
  const canAsk = !busy && trimmed.length >= 3 && trimmed.length <= MAX_QUESTION && client.canvasAdvice !== undefined;

  const submit = async () => {
    if (!client.canvasAdvice || !canAsk) {
      return;
    }
    const request: CanvasAdviceRequest = {
      design: graph.design as CanvasAdviceRequest["design"],
      focus_module_id: module.id,
      question: trimmed,
      modules: graph.modules.map((item) => ({
        id: item.id,
        name: item.name,
        kind: item.kind,
        width: item.width,
        depth: item.depth ?? null,
        ports: item.ports.map((port) => ({
          id: port.id,
          name: port.name,
          direction: port.direction,
          width: port.width,
        })),
      })),
      nets: graph.nets.map((net) => ({
        from_module: net.from_module,
        from_port: net.from_port,
        to_module: net.to_module,
        to_port: net.to_port,
      })),
    };
    const ticket = sequence.current + 1;
    sequence.current = ticket;
    setBusy(true);
    setError(null);
    try {
      const result = await client.canvasAdvice(request);
      if (sequence.current === ticket) {
        setAdvice(result);
      }
    } catch (cause) {
      if (sequence.current === ticket) {
        setError(cause);
        setAdvice(null);
      }
    } finally {
      if (sequence.current === ticket) {
        setBusy(false);
      }
    }
  };

  return (
    <div className="designer-inspector designer-advice">
      <p className="designer-section-title">AI advice · {module.name}</p>
      <p className="muted designer-note">
        Context sent: this block&apos;s ports, its wiring and the registered {graph.design}{" "}
        specification. Nothing else is executed.
      </p>

      <div className="designer-presets">
        {PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            className="button small"
            onClick={() => setQuestion(preset.question)}
            disabled={busy}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <label className="field">
        <span>Question</span>
        <textarea
          rows={3}
          maxLength={MAX_QUESTION}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          disabled={busy}
        />
      </label>
      <div className="row">
        <button type="button" className="button button-primary" onClick={submit} disabled={!canAsk}>
          {busy ? "Asking…" : "Ask AI"}
        </button>
        <span className="muted designer-char-count">
          {trimmed.length}/{MAX_QUESTION}
        </span>
      </div>
      {client.canvasAdvice === undefined ? (
        <p className="inline-error">This client build has no advice endpoint.</p>
      ) : null}

      {error !== null ? (
        <div className="designer-advice-error">
          <p className="inline-error">{friendlyFailure(error)}</p>
          <details>
            <summary>Technical detail</summary>
            <p className="mono">{errorMessage(error)}</p>
          </details>
        </div>
      ) : null}

      {advice !== null ? (
        <div className="designer-advice-result">
          <p className="designer-advice-summary">{advice.summary}</p>
          <ul className="plain-list">
            {advice.items.map((item, index) => (
              <li key={`${item.title}-${index}`}>
                <span className={`badge badge-${severityTone(item.severity)}`}>{item.severity}</span>{" "}
                <strong>{item.title}</strong>
                <p>{item.detail}</p>
                <p className="muted designer-basis">basis: {item.basis}</p>
              </li>
            ))}
          </ul>
          <p className="muted designer-note">
            Generated by {advice.provenance}
            {advice.model ? ` (model ${advice.model})` : ""} · mode {advice.mode}
          </p>
          <p className="muted designer-note">{advice.disclaimer}</p>
          <details>
            <summary>Context used</summary>
            <dl className="kv">
              <dt>Specification</dt>
              <dd className="mono">
                v{advice.context.specification_version} · {advice.context.specification_digest.slice(0, 20)}…
              </dd>
              <dt>Neighbour blocks</dt>
              <dd>{advice.context.neighbours}</dd>
              <dt>Ignored nets</dt>
              <dd>{advice.context.ignored_nets}</dd>
              <dt>Undriven inputs</dt>
              <dd className="mono">
                {advice.context.undriven_inputs.length === 0
                  ? "none"
                  : advice.context.undriven_inputs.join(", ")}
              </dd>
              <dt>Width mismatches</dt>
              <dd className="mono">
                {advice.context.width_mismatches.length === 0
                  ? "none"
                  : advice.context.width_mismatches.join("; ")}
              </dd>
            </dl>
          </details>
        </div>
      ) : null}
    </div>
  );
}
