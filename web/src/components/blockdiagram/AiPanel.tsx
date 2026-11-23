/**
 * 画布右侧 AI 建议面板：把当前选中块的上下文发到 /v2/canvas/advice 提问。
 *
 * 诚实边界（与旧画布一致）：
 * - 建议只是模型输出，不是仿真/lint/形式结论，服务端响应自带 disclaimer；
 * - 服务端未配置模型时只显示"不可用"，绝不本地编造建议；
 * - 请求格式沿用旧面板：design / focus_module_id / question / modules / nets，
 *   不新增字段，也不改后端契约。
 *
 * A1 的可见性要求：未选中块时也要有入口（说明 + 禁用输入框），
 * 工具条与右键菜单的 "Ask AI" 通过 focusSignal 把焦点送到这里的提问框。
 */
import { useEffect, useMemo, useRef, useState } from "react";

import { useApi } from "../../api/provider";
import { ApiError } from "../../api/client";
import type { CanvasAdvice, CanvasAdviceRequest } from "../../api/types";
import { scopeToLegacy } from "../../lib/blockdiagram/doc";
import { errorMessage } from "../../lib/errors";
import type { BlockEditor } from "./useBlockEditor";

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

interface AiPanelProps {
  editor: BlockEditor;
  /** 每次由工具条/右键菜单触发时自增；变化即把焦点送到提问框。 */
  focusSignal: number;
}

export function AiPanel({ editor, focusSignal }: AiPanelProps): JSX.Element {
  const { client } = useApi();
  const block = editor.selectedBlocks.length === 1 ? editor.selectedBlocks[0] ?? null : null;
  const graph = useMemo(() => scopeToLegacy(editor.doc, editor.scopeId), [editor.doc, editor.scopeId]);

  const [question, setQuestion] = useState(PRESETS[0]?.question ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [advice, setAdvice] = useState<CanvasAdvice | null>(null);
  const sequence = useRef(0);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const focusSeen = useRef(focusSignal);

  // 换选中块后旧建议不再适用；进行中的请求结果作废。
  useEffect(() => {
    sequence.current += 1;
    setAdvice(null);
    setError(null);
    setBusy(false);
  }, [block?.id]);

  // 工具条 / 右键菜单的 "Ask AI"：没有选中块时聚焦面板本身（输入框是禁用的）。
  useEffect(() => {
    if (focusSignal === focusSeen.current) {
      return;
    }
    focusSeen.current = focusSignal;
    if (block === null) {
      panelRef.current?.focus();
    } else {
      textareaRef.current?.focus();
    }
  }, [block, focusSignal]);

  const trimmed = question.trim();
  const canAsk =
    block !== null &&
    !busy &&
    trimmed.length >= 3 &&
    trimmed.length <= MAX_QUESTION &&
    client.canvasAdvice !== undefined;

  const submit = async (): Promise<void> => {
    if (block === null || !client.canvasAdvice || !canAsk) {
      return;
    }
    const request: CanvasAdviceRequest = {
      design: graph.design as CanvasAdviceRequest["design"],
      focus_module_id: block.id,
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
    <div className="blocks-inspector blocks-ai" ref={panelRef} tabIndex={-1} aria-label="AI advice">
      <p className="blocks-rail-title">AI review{block === null ? "" : ` · ${block.name}`}</p>

      {block === null ? (
        <p className="muted blocks-rail-empty">
          Select a block to ask the AI about its ports, wiring and the registered specification.
        </p>
      ) : (
        <p className="muted blocks-rail-note">
          Context sent: this block&apos;s ports, its wiring and the registered {graph.design} specification.
          Nothing else is executed.
        </p>
      )}

      <div className="designer-presets">
        {PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            className="button small"
            onClick={() => {
              setQuestion(preset.question);
              textareaRef.current?.focus();
            }}
            disabled={block === null || busy}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <label className="field">
        <span>Question</span>
        <textarea
          ref={textareaRef}
          rows={2}
          maxLength={MAX_QUESTION}
          value={question}
          placeholder={block === null ? "Select a block first" : undefined}
          onChange={(event) => setQuestion(event.target.value)}
          disabled={block === null || busy}
        />
      </label>
      <div className="row">
        <button type="button" className="button button-primary" onClick={() => void submit()} disabled={!canAsk}>
          {busy ? "Asking…" : "Ask AI"}
        </button>
        <span className="muted designer-char-count">
          {trimmed.length}/{MAX_QUESTION}
        </span>
      </div>
      {client.canvasAdvice === undefined ? (
        <p className="inline-error">This client build has no advice endpoint.</p>
      ) : null}
      <p className="muted blocks-rail-note">
        Model output only — never a simulation, lint or formal result. Draft stays in this browser.
      </p>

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
          <p className="muted blocks-rail-note">
            Generated by {advice.provenance}
            {advice.model ? ` (model ${advice.model})` : ""} · mode {advice.mode}
          </p>
          <p className="muted blocks-rail-note">{advice.disclaimer}</p>
        </div>
      ) : null}
    </div>
  );
}
