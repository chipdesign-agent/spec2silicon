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
import { useEffect, useMemo, useRef, useState, type ComponentProps } from "react";

import { Link } from "react-router-dom";
import { ApiError } from "../../api/shared";
import type { CanvasAdvice, CanvasAdviceDesignId, CanvasAdviceRequest } from "../../api/canvasAdvice";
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
import { CopilotActions, CopilotHistory, followUp, revealReply, useCopilot, type AssistantIntent } from "../AssistantDrawer";
import { GenerateDiagramPanel } from "./GenerateDiagramPanel";
import { useT, useI18n } from "../../i18n/I18nContext";
import type { BlockEditor } from "./useBlockEditor";
import { AlertIcon, CheckIcon, ErrorIcon, InfoIcon } from "./icons";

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
    return [{ label: "Explain this diagram", question: "Explain the blocks and connections in this diagram." }];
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
  /** Registered design identity; assets canvases use a UUID in the document itself. */
  design?: CanvasAdviceDesignId;
  requestAdvice: (request: CanvasAdviceRequest) => Promise<CanvasAdvice>;
  requestRunAdvice?: (runId: string, request: CanvasAdviceRequest) => Promise<CanvasAdvice>;
  runContext?: { runId: string; revisionId: string; flow: string; state: string; resultAvailable: boolean } | null;
  implementationUrl: string;
  opening: AssistantIntent | null;
  changes: Omit<ComponentProps<typeof GenerateDiagramPanel>, "composer">;
}

export function AiAssistant({ editor, design, requestAdvice, requestRunAdvice, runContext = null, implementationUrl, opening, changes }: AiAssistantProps): JSX.Element {
  const t = useT();
  const selectedNet = editor.selectedNet;
  const selectedBlock = editor.selectedBlocks.length === 1
    ? editor.selectedBlocks[0] ?? null
    : null;
  // selectedBlocks 是派生的对象列表而不是 id 列表；选中连线时回落到连线起点块。
  const block = selectedBlock ?? (selectedNet === null ? null : editor.doc.blocks[selectedNet.from.block] ?? null);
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

  const zh = useI18n().lang === "zh";
  const session = useCopilot();
  const { question, setQuestion, setIntent, intent } = session;
  const focus = selectedNet
    ? 'Net ' + selectedNet.id + ' · ' + selectedNet.from.block + '.' + selectedNet.from.port + ' → ' + selectedNet.to.block + '.' + selectedNet.to.port
    : editor.selectedBlocks.map(item => item.name).join(", ");
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    if (opening) setIntent(opening === "change" ? "change" : null);
  }, [opening, setIntent]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [advice, setAdvice] = useState<CanvasAdvice | null>(null);
  const [adviceFocus, setAdviceFocus] = useState<{ id: string; name: string } | null>(null);
  const [askedQuestion, setAskedQuestion] = useState("");
  const [askedScope, setAskedScope] = useState("");
  const sequence = useRef(0);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  // 换选中对象后旧建议不再适用；进行中的请求结果作废。
  useEffect(() => {
    if (advice) session.remember({question: askedQuestion, summary: advice.summary, scope: askedScope});
    sequence.current += 1;
    setGeneration(n => n + 1);
    setAdvice(null);
    setError(null);
    setBusy(false);
    setAdviceFocus(null);
  }, [editor.doc, focus, block?.id, editor.scopeId, selectedNet?.id, runContext?.runId, runContext?.revisionId]);

  const trimmed = question.trim();
  const canAsk =
    graph.modules.length > 0 &&
    !busy &&
    trimmed.length >= 3 &&
    trimmed.length <= MAX_QUESTION;

  const ask = async (text: string): Promise<void> => {
    if (graph.modules.length === 0 || text.length < 3 || busy) {
      return;
    }
    const continued = followUp(text, advice?.summary, MAX_QUESTION);
    const prompt = (selectedNet || editor.selectedBlocks.length > 1) ? continued + "\nSelection: " + focus : continued;
    const linkedEvidence = !!design && !!runContext?.resultAvailable && !!requestRunAdvice;
    const contextualQuestion = runContext && !linkedEvidence
      ? `${prompt}\n\nSelected run metadata: run=${runContext.runId}; revision=${runContext.revisionId}; flow=${runContext.flow}; state=${runContext.state}; report_available=${runContext.resultAvailable}. Review the current diagram against this metadata only. Do not claim to have inspected the run report or infer simulation, synthesis, or signoff results.`
      : prompt;
    if (contextualQuestion.length > MAX_QUESTION) {
      setError(new Error("The selected run context makes this question too long. Shorten the question and try again."));
      return;
    }
    const request: CanvasAdviceRequest = {
      design: design ?? null,
      focus_module_id: block?.id ?? null,
      question: prompt,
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
    setAdvice(null);
    setGeneration(n => n + 1);
    if (advice) session.remember({ question: askedQuestion, summary: advice.summary, scope: locationText });
    setAskedScope(locationText);
    setAskedQuestion(text);
    try {
      const result = linkedEvidence && runContext && requestRunAdvice
        ? await requestRunAdvice(runContext.runId, request)
        : await requestAdvice({ ...request, question: contextualQuestion });
      if (sequence.current === ticket) {
        setAdvice(result);
        setQuestion("");
        setIntent(null);
        setAdviceFocus(block ? { id: block.id, name: block.name } : null);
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

  const locationText = (selectedNet || editor.selectedBlocks.length > 1) ? focus :
    block === null
      ? `${changes.canvasDesignKey || changes.designId.slice(0, 12)} · ${zh ? "整个层级" : "whole scope"}`
      : `${block.name} · ${kindLabel(block.kind)} · ${block.ports.length} ports · ${focusNets.length} nets`;

  const transcript = (
    <div className="ws-ai" aria-label={t("rail.ai")}>
      <div className="ws-ai-context">
        <span className="ws-ai-context-label">{focus ? (zh ? "选中对象" : "Selected object") : (zh ? "当前范围" : "Scope context")}</span>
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

      <details className="ws-ai-section assistant-system-facts">
        <summary>{zh ? "本地检查" : "Local analysis"}</summary>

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
      </details>

      <section className="ws-ai-section" aria-label="AI review">
        <div className="ws-ai-asks">
          {(graph.modules.length ? asksFor(block) : []).map((entry) => (
            <button
              key={entry.label}
              type="button"
              className="ws-ask-chip"
              title={entry.question}
              disabled={busy}
              onClick={() => { setIntent("explain"); setQuestion(entry.question); textareaRef.current?.focus(); }}
            >
              {entry.label}
            </button>
          ))}
        </div>
        {runContext ? <div className="ws-ai-run-context">
          <span className="ws-ai-note">Selected run context</span>
          <code>{runContext.runId}</code> · revision <code>{runContext.revisionId}</code> · {runContext.flow} · {runContext.state}
          <p className="muted ws-ai-note">{design && runContext.resultAvailable
            ? "The review request loads this run's published report server-side and binds it to the immutable revision. The current canvas may differ."
            : "This review uses the run metadata and the current canvas."}</p>
          {block ? <button type="button" className="ws-ask-chip" disabled={busy || !design || !runContext.resultAvailable}
            onClick={() => { const prompt = "Explain how the selected block in the current diagram relates to this run's revision and status. State clearly what cannot be concluded without the run report."; setQuestion(prompt); void ask(prompt); }}>
            Analyze selected run context
          </button> : null}
        </div> : null}
        {graph.modules.length === 0 ? (
          <p className="muted ws-ai-note">
            {zh ? "模块图为空。可描述电路生成候选图，或查看已有的物理运行。" :
              "This diagram is empty. Describe a circuit to preview a diagram or review an existing physical run."}
          </p>
        ) : null}

        <Link to={implementationUrl} className="copilot-link">
          {zh ? "在物理设计中打开 Copilot →" : "Open Copilot in physical design →"}
        </Link>
        <CopilotHistory turns={session.history} />
        {busy ? <p role="status" className="muted ws-ai-note">Reviewing the current context…</p> : null}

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
          <div ref={revealReply} className="ws-advice assistant-answer" role="status">
            <small>{askedScope}</small>
            <p className="assistant-draft muted">{askedQuestion}</p>
            <p className="ws-advice-summary">{advice.summary}</p>
            {advice.run_evidence ? <details className="ws-ai-linked-evidence" open>
              <summary>Linked published evidence · {advice.run_evidence.run_kind} · {advice.run_evidence.state}</summary>
              <p>Run <code>{advice.run_evidence.run_id}</code> · revision <code>{advice.run_evidence.design_revision_id}</code></p>
              {advice.run_evidence.source_checksum ? <p>Source checksum <code>{advice.run_evidence.source_checksum}</code></p> : null}
              <ul>{advice.run_evidence.facts.slice(0, 16).map((fact) => <li key={`${fact.name}:${fact.source}`}>
                <code>{fact.name}</code>: {fact.value} <small>({fact.source})</small>
              </li>)}</ul>
              {advice.run_evidence.facts.length > 16 ? <p className="muted">Showing 16 of {advice.run_evidence.facts.length} linked facts.</p> : null}
            </details> : null}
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
            <button type="button" className="button small" onClick={() => {
              setQuestion([askedQuestion, advice.summary, ...advice.items.map(item => item.detail)].join("\n\n").slice(0, MAX_QUESTION));
              setIntent("change");
              textareaRef.current?.focus();
            }}>{t("assistant.change")}</button>
          </div>
        )}
      </section>

    </div>
  );
  return (
    <GenerateDiagramPanel {...changes} key={generation} focusName={focus}
      composer={{ transcript, text: followUp(question.trim(), advice?.summary, MAX_QUESTION), render: (generating, canGenerate, generate) => {
        const change = intent === "change";
        const pending = busy || generating;
        return <form className="assistant-composer stack" data-assistant-composer onSubmit={event => {
          event.preventDefault();
          if (pending) return;
          if (change) generate();
          else if (canAsk) void ask(trimmed);
        }}>
          {graph.modules.length > 0 ? <CopilotActions session={session} disabled={pending}
            review={zh ? "检查当前范围的连接、端口宽度和复位。" : "Check connections, port widths and reset handling in the current scope."} /> : <button type="button" className="button small" disabled={pending || changes.disabled}
              onClick={() => {
                setIntent("change");
                if (!trimmed) setQuestion(zh ? "生成一个带同步复位的计数器" : "Generate a counter with synchronous reset.");
                textareaRef.current?.focus();
              }}>
              {zh ? (trimmed ? "按描述生成" : "示例 · 同步计数器") : (trimmed ? "Generate diagram" : "Example · Counter")}
            </button>}
          <textarea ref={textareaRef} rows={4} maxLength={MAX_QUESTION}
            aria-label={change ? (zh ? "希望如何修改？" : "What would you like to change?") : (zh ? "提问" : "Question")}
            placeholder={!graph.modules.length ? (zh ? "生成一个带同步复位的计数器…" : "Generate a counter with synchronous reset…")
              : zh ? "检查当前设计，或描述想要的修改…" : "Check this design or describe a change…"}
            value={question} onChange={event => setQuestion(event.target.value)} disabled={pending} />
          {change && changes.disabled && <small>{zh ? "当前画布为只读。" : "This canvas is read-only."}</small>}
          {change && !changes.disabled && trimmed.length < 8 && <small>{zh ? "请至少输入 8 个字符描述修改。" : "Describe the change in at least 8 characters."}</small>}
          <div className="ws-ai-input-row">
            <span className="muted ws-ai-count">{trimmed.length}/{MAX_QUESTION}</span>
            <button type="submit" className="button button-primary small" disabled={pending || !(change ? canGenerate : canAsk)}>
              {pending ? "…" : change ? (zh ? "预览模块图修改" : "Propose diagram changes") : (zh ? "提问" : "Ask")}
            </button>
          </div>
        </form>;
      } }} />
  );
}
