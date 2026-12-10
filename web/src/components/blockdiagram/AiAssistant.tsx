/**
 * AI Assistant：围绕当前选择工作的工程助手，而不是功能说明书。
 *
 * 两段信息严格分开：
 * 1) Local facts —— 由 analysis.ts 的纯函数从当前图算出来（位宽表、未连接端口、
 *    四族结构检查），点击可定位到画布对象，永远不会被模型输出覆盖；
 * 2) Model review —— v3 工作区 advice 端点的真实返回，标注 provenance 与 mode，
 *    明确不是仿真 / lint / formal 结论。
 *
 * 请求体沿用旧面板字段（design / focus_module_id / question / modules / nets），
 * 由调用方绑定当前工作区；模型不可用时只显示不可用，不在本地编造建议。
 */
import { useEffect, useMemo, useRef, useState } from "react";

import { ApiError } from "../../api/shared";
import type { CanvasAdvice, CanvasAdviceRequest } from "../../api/canvasAdvice";
import {
  checkSummary,
  findingsFromIssues,
  portFacts,
  unconnectedPorts,
  widthTable,
  type CheckRow,
} from "../../lib/blockdiagram/analysis";
import { listNets, scopeToLegacy } from "../../lib/blockdiagram/doc";
import { kindLabel } from "../../lib/blockdiagram/kinds";
import { errorMessage } from "../../lib/errors";
import type { CanvasBlock } from "../../lib/blockdiagram/types";
import type { BlockEditor } from "./useBlockEditor";
import { AlertIcon, CheckIcon, ErrorIcon, InfoIcon, SparkleIcon } from "./icons";

const MAX_QUESTION = 2000;

interface QuickAsk {
  label: string;
  question: string;
}

const BASE_ASKS: readonly QuickAsk[] = [
  {
    label: "Review widths",
    question: "Compare the ports and connected nets of the selected object and report any width mismatch.",
  },
  {
    label: "Check reset handling",
    question: "Review the reset strategy of the selected block and list ambiguous or missing reset behaviour.",
  },
  {
    label: "Suggest timing improvements",
    question: "Suggest timing improvements for this block from the shown wiring only; do not invent timing numbers.",
  },
  { label: "Explain this block", question: "Explain this block's responsibility and how it connects to its neighbours." },
];

function asksFor(block: CanvasBlock | null): QuickAsk[] {
  if (block === null) {
    // 后端契约要求 focus_module_id：没有选中块时不做模型评审，只保留本地分析。
    return [];
  }
  const extra: QuickAsk[] = [];
  if (block.kind === "register") {
    extra.push({ label: "Check pointer overflow", question: `Check whether ${block.name} can overflow or wrap unexpectedly.` });
  }
  if (block.kind === "counter") {
    extra.push({ label: "Check counter overflow", question: `Check the wrap and overflow behaviour of ${block.name}.` });
  }
  if (block.kind === "memory" || block.kind === "fifo") {
    extra.push({
      label: "Explain read/write ports",
      question: `Explain how ${block.name} is written and read, and what the connected nets imply.`,
    });
  }
  if (block.kind === "logic") {
    extra.push({ label: "Review logic dependencies", question: `Review the logic dependencies around ${block.name}.` });
  }
  return [...BASE_ASKS, ...extra];
}

function friendlyFailure(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 503 || error.code === "LLM_UNAVAILABLE") {
      return "AI review is unavailable: this server has no model configured. Nothing was generated.";
    }
    if (error.code === "API_UPGRADE_REQUIRED") {
      return "This server does not expose the advice endpoint yet. Nothing was generated locally.";
    }
    if (error.status === 502) {
      return "The model response failed validation and was discarded.";
    }
    if (error.status === 422) {
      return "The server rejected the request. Check the diagram size and question length.";
    }
    if (error.status === 401) {
      return "Sign in to this workspace before advice can be requested.";
    }
  }
  return "AI review failed. Nothing was generated.";
}

function severityTone(severity: string): "bad" | "warn" | "info" {
  if (severity === "error") {
    return "bad";
  }
  return severity === "warning" ? "warn" : "info";
}

function CheckStatusIcon({ status }: { status: CheckRow["status"] }): JSX.Element {
  if (status === "error") {
    return <ErrorIcon size={13} className="ws-status-icon is-bad" />;
  }
  if (status === "warning") {
    return <AlertIcon size={13} className="ws-status-icon is-warn" />;
  }
  if (status === "info") {
    return <InfoIcon size={13} className="ws-status-icon is-muted" />;
  }
  return <CheckIcon size={13} className="ws-status-icon is-ok" />;
}

interface AiAssistantProps {
  editor: BlockEditor;
  /** 每次由工具条 / 右键菜单触发时自增；变化即把焦点送到提问框。 */
  focusSignal: number;
  requestAdvice: (request: CanvasAdviceRequest) => Promise<CanvasAdvice>;
}

export function AiAssistant({ editor, focusSignal, requestAdvice }: AiAssistantProps): JSX.Element {
  const block = editor.selectedBlocks.length === 1 ? editor.selectedBlocks[0] ?? null : null;
  const graph = useMemo(() => scopeToLegacy(editor.doc, editor.scopeId), [editor.doc, editor.scopeId]);
  const facts = useMemo(() => portFacts(editor.doc, editor.scopeId), [editor.doc, editor.scopeId]);
  const widths = useMemo(() => widthTable(facts, 6), [facts]);
  const open = useMemo(() => unconnectedPorts(facts), [facts]);
  const checks = useMemo(() => checkSummary(editor.issues), [editor.issues]);
  const findings = useMemo(() => findingsFromIssues(editor.issues).slice(0, 5), [editor.issues]);
  const nets = useMemo(() => listNets(editor.doc, editor.scopeId), [editor.doc, editor.scopeId]);

  const focusNets = useMemo(() => {
    if (block === null) {
      return [];
    }
    return nets.filter((net) => net.from.block === block.id || net.to.block === block.id);
  }, [block, nets]);

  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [advice, setAdvice] = useState<CanvasAdvice | null>(null);
  const [adviceFocus, setAdviceFocus] = useState<{ id: string; name: string } | null>(null);
  const sequence = useRef(0);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const focusSeen = useRef(focusSignal);

  // 换选中对象后旧建议不再适用；进行中的请求结果作废。
  useEffect(() => {
    sequence.current += 1;
    setAdvice(null);
    setError(null);
    setBusy(false);
    setAdviceFocus(null);
  }, [block?.id, editor.scopeId]);

  useEffect(() => {
    if (focusSignal === focusSeen.current) {
      return;
    }
    focusSeen.current = focusSignal;
    textareaRef.current?.focus();
    // jsdom 没有 scrollIntoView；只做能力检测，不把测试环境当运行时依赖。
    const panel = panelRef.current;
    if (panel !== null && typeof panel.scrollIntoView === "function") {
      panel.scrollIntoView({ block: "nearest" });
    }
  }, [focusSignal]);

  const trimmed = question.trim();
  const canAsk =
    block !== null &&
    !busy &&
    trimmed.length >= 3 &&
    trimmed.length <= MAX_QUESTION;

  const ask = async (text: string): Promise<void> => {
    if (block === null || text.length < 3) {
      return;
    }
    const request: CanvasAdviceRequest = {
      design: graph.design as CanvasAdviceRequest["design"],
      focus_module_id: block.id,
      question: text,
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
      const result = await requestAdvice(request);
      if (sequence.current === ticket) {
        setAdvice(result);
        setAdviceFocus({ id: block.id, name: block.name });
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

  const locationText =
    block === null
      ? `${editor.design} · whole scope`
      : `${block.name} · ${kindLabel(block.kind)} · ${block.ports.length} ports · ${focusNets.length} nets`;

  return (
    <div className="ws-ai" ref={panelRef} aria-label="AI assistant">
      <div className="ws-ai-context">
        <span className="ws-ai-context-label">{block === null ? "Scope context" : "Selected object"}</span>
        <span className="ws-ai-context-value mono">{locationText}</span>
        {block === null ? null : (
          <div className="ws-ai-chips">
            {block.ports.slice(0, 4).map((port) => (
              <span key={port.id} className="ws-chip mono">
                {port.name}[{Math.max(0, port.width - 1)}:0] {port.direction === "input" ? "in" : "out"}
              </span>
            ))}
            {focusNets.length > 0 ? <span className="ws-chip muted">{focusNets.length} connected nets</span> : null}
          </div>
        )}
      </div>

      <section className="ws-ai-section" aria-label="Local analysis">
        <div className="ws-ai-section-head">
          <span className="ws-panel-title">Local analysis</span>
          <span className="muted ws-ai-note">computed from this diagram</span>
        </div>

        <ul className="ws-check-list">
          {checks.map((row) => (
            <li key={row.id} className="ws-check-row">
              <CheckStatusIcon status={row.status} />
              <span className="ws-check-title">{row.title}</span>
              <span className="muted ws-check-count">{row.count === 0 ? "ok" : row.count}</span>
            </li>
          ))}
        </ul>

        <div className="ws-ai-subhead">
          <span>Widths</span>
          <button
            type="button"
            className="link-button"
            onClick={() => {
              const first = facts[0];
              if (first !== undefined) {
                editor.setSelection({ blocks: [first.blockId], net: null });
                editor.centerOnBlock(first.blockId);
              }
            }}
          >
            Locate first block
          </button>
        </div>
        {widths.length === 0 ? (
          <p className="muted ws-ai-note">No ports in this scope.</p>
        ) : (
          <ul className="ws-width-list">
            {widths.map((row) => {
              const source = facts.find((fact) => fact.portName === row.name);
              return (
                <li key={row.name}>
                  <button
                    type="button"
                    className={`ws-width-row${row.conflict ? " is-conflict" : ""}`}
                    onClick={() => {
                      if (source === undefined) {
                        return;
                      }
                      editor.setSelection({ blocks: [source.blockId], net: null });
                      editor.centerOnBlock(source.blockId);
                    }}
                    title={source === undefined ? row.name : `${source.blockName}.${source.portName}`}
                  >
                    <span className="mono ws-width-name">{row.name}</span>
                    <span className="mono ws-width-value">
                      {row.widths.map((width) => `${width}b`).join(" / ")}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        {open.length === 0 ? (
          <p className="muted ws-ai-note">Every port in scope is connected.</p>
        ) : (
          <div className="ws-open-ports">
            <span className="ws-ai-subhead-label">Unconnected ports</span>
            <ul className="ws-open-list">
              {open.slice(0, 5).map((item) => (
                <li key={item.blockId}>
                  <button
                    type="button"
                    className="link-button mono"
                    onClick={() => {
                      editor.setSelection({ blocks: [item.blockId], net: null });
                      editor.centerOnBlock(item.blockId);
                    }}
                  >
                    {item.blockName}: {item.ports.join(", ")}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {findings.length === 0 ? null : (
          <div className="ws-findings">
            <span className="ws-ai-subhead-label">Problems</span>
            <ul className="ws-finding-list">
              {findings.map((finding) => (
                <li key={finding.id}>
                  <button
                    type="button"
                    className="ws-finding-row"
                    onClick={() => {
                      if (finding.netId !== null) {
                        editor.setSelection({ blocks: [], net: finding.netId });
                        editor.centerOnNet(finding.netId);
                        return;
                      }
                      if (finding.blockId !== null) {
                        editor.setSelection({ blocks: [finding.blockId], net: null });
                        editor.centerOnBlock(finding.blockId);
                      }
                    }}
                  >
                    <span className={`badge badge-${severityTone(finding.severity)}`}>
                      {finding.severity === "error" ? "E" : finding.severity === "warning" ? "W" : "I"}
                    </span>
                    <span className="ws-finding-text">{finding.detail}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <section className="ws-ai-section" aria-label="AI review">
        <div className="ws-ai-section-head">
          <span className="ws-panel-title">AI review</span>
          <SparkleIcon size={13} />
        </div>

        <div className="ws-ai-asks">
          {asksFor(block).map((entry) => (
            <button
              key={entry.label}
              type="button"
              className="ws-ask-chip"
              title={entry.question}
              disabled={busy}
              onClick={() => {
                setQuestion(entry.question);
                void ask(entry.question);
              }}
            >
              {entry.label}
            </button>
          ))}
        </div>
        {block === null ? (
          <p className="muted ws-ai-note">
            Select a block to run a model review; local analysis above already covers the whole scope.
          </p>
        ) : null}

        {busy ? <p className="muted ws-ai-note">Reviewing the current context…</p> : null}

        {error === null ? null : (
          <div className="ws-ai-error">
            <p className="inline-error">{friendlyFailure(error)}</p>
            <details>
              <summary>Technical detail</summary>
              <p className="mono">{errorMessage(error)}</p>
            </details>
          </div>
        )}

        {advice === null ? null : (
          <div className="ws-advice">
            <p className="ws-advice-summary">{advice.summary}</p>
            <ul className="ws-advice-items">
              {advice.items.map((item, index) => (
                <li key={`${item.title}-${index}`} className="ws-advice-item">
                  <div className="ws-advice-head">
                    <span className={`badge badge-${severityTone(item.severity)}`}>{item.severity}</span>
                    <strong>{item.title}</strong>
                  </div>
                  <p className="ws-advice-detail">{item.detail}</p>
                  <div className="ws-advice-foot">
                    <span className="muted ws-advice-basis">basis: {item.basis}</span>
                    {adviceFocus === null ? null : (
                      <button
                        type="button"
                        className="link-button"
                        onClick={() => {
                          editor.setSelection({ blocks: [adviceFocus.id], net: null });
                          editor.centerOnBlock(adviceFocus.id);
                        }}
                      >
                        Locate {adviceFocus.name}
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
            <p className="muted ws-ai-note">
              {advice.provenance}
              {advice.model ? ` · ${advice.model}` : ""} · mode {advice.mode} · model output, not simulation or formal
              evidence.
            </p>
          </div>
        )}
      </section>

      <form
        className="ws-ai-input"
        onSubmit={(event) => {
          event.preventDefault();
          void ask(trimmed);
        }}
      >
        <textarea
          ref={textareaRef}
          rows={2}
          maxLength={MAX_QUESTION}
          aria-label="Question"
          placeholder={block === null ? "Select a block to ask about it" : `Ask about ${block.name}…`}
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          disabled={busy || block === null}
        />
        <div className="ws-ai-input-row">
          <span className="muted ws-ai-count">
            {trimmed.length}/{MAX_QUESTION}
          </span>
          <button type="submit" className="button button-primary small" disabled={!canAsk}>
            {busy ? "Asking…" : "Ask"}
          </button>
        </div>
      </form>
    </div>
  );
}
