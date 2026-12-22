/**
 * 底部可折叠工作区：Problems / Local Checks / Simulation / Synthesis / Console / Agent Logs。
 *
 * 数据边界（与红线一致）：
 * - Problems 与 Local Checks 来自本页的结构检查（lintScope + analysis.ts），
 *   每条都能定位到块或连线；
 * - Simulation / Synthesis / Agent Logs 在本页没有真实数据源，只显示诚实空状态
 *   并指向真实的后端入口（/runs/new、/runs），不编造状态；
 * - Console 是编辑器自身的真实事件流（草稿保存、scope 切换、问题数变化…），不是模拟日志。
 */
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

import {
  checkSummary,
  findingsFromIssues,
  issueTitle,
  portFacts,
  unconnectedPorts,
  widthTable,
  type CheckRow,
  type Finding,
} from "../../lib/blockdiagram/analysis";
import { tablistTarget } from "../../lib/tablist";
import { useT } from "../../i18n/I18nContext";
import type { BlockEditor } from "./useBlockEditor";
import {
  AlertIcon,
  CheckIcon,
  ErrorIcon,
  InfoIcon,
  PlayIcon,
  TerminalIcon,
  WaveIcon,
} from "./icons";

export type DockTab = "problems" | "checks" | "generation" | "simulation" | "synthesis" | "history" | "console" | "agent";

const TABS: readonly { id: DockTab; labelKey: string }[] = [
  { id: "problems", labelKey: "dock.problems" },
  { id: "checks", labelKey: "dock.checks" },
  { id: "generation", labelKey: "dock.generation" },
  { id: "simulation", labelKey: "dock.simulation" },
  { id: "synthesis", labelKey: "dock.synthesis" },
  { id: "history", labelKey: "dock.history" },
  { id: "console", labelKey: "dock.console" },
  { id: "agent", labelKey: "dock.agent" },
];

function statusIcon(status: CheckRow["status"] | "pending"): JSX.Element {
  switch (status) {
    case "error":
      return <ErrorIcon size={13} className="ws-status-icon is-bad" />;
    case "warning":
      return <AlertIcon size={13} className="ws-status-icon is-warn" />;
    case "passed":
      return <CheckIcon size={13} className="ws-status-icon is-ok" />;
    case "pending":
      return <InfoIcon size={13} className="ws-status-icon is-muted" />;
    default:
      return <InfoIcon size={13} className="ws-status-icon is-muted" />;
  }
}

function severityStatus(severity: Finding["severity"]): CheckRow["status"] {
  if (severity === "error") {
    return "error";
  }
  return severity === "warning" ? "warning" : "info";
}

function EmptyEvidence({ title, detail }: { title: string; detail: string }): JSX.Element {
  return (
    <div className="ws-dock-empty">
      <p className="ws-dock-empty-title">{title}</p>
      <p className="muted">{detail}</p>
    </div>
  );
}

interface WorkspaceDockProps {
  editor: BlockEditor;
  open: boolean;
  tab: DockTab;
  height: number;
  onTab: (tab: DockTab) => void;
  onClose: () => void;
  onHeightChange: (height: number) => void;
  simulationContent?: ReactNode;
  synthesisContent?: ReactNode;
  historyContent?: ReactNode;
  generationContent?: ReactNode;
}

export function WorkspaceDock({ editor, open, tab, height, onTab, onClose, onHeightChange, generationContent, simulationContent, synthesisContent, historyContent }: WorkspaceDockProps): JSX.Element {
  const t = useT();
  const checks = checkSummary(editor.issues);
  const findings = findingsFromIssues(editor.issues);
  const facts = portFacts(editor.doc, editor.scopeId);
  const widths = widthTable(facts, 12);
  const disconnected = unconnectedPorts(facts);
  const failing = checks.filter((row) => row.status === "error" || row.status === "warning").length;

  const [log, setLog] = useState<string[]>([]);
  const previous = useRef({
    save: editor.saveState,
    scope: editor.scopeId,
    issues: editor.issues.length,
    layout: editor.layoutRunning,
    undo: editor.undoLabel,
  });

  // 编辑器真实事件流：只在状态发生迁移时追加一行，不伪造时间戳。
  useEffect(() => {
    const prev = previous.current;
    const lines: string[] = [];
    if (prev.save !== editor.saveState) {
      lines.push(`draft: ${editor.saveState}`);
    }
    if (prev.scope !== editor.scopeId) {
      const name = editor.scopePath[editor.scopePath.length - 1]?.name ?? "root";
      lines.push(`scope: ${name}`);
    }
    if (prev.issues !== editor.issues.length) {
      lines.push(`structural issues: ${editor.issues.length}`);
    }
    if (prev.layout !== editor.layoutRunning) {
      lines.push(editor.layoutRunning ? "layout: running" : "layout: finished");
    }
    if (prev.undo !== editor.undoLabel && editor.undoLabel !== null) {
      lines.push(`edit: ${editor.undoLabel}`);
    }
    previous.current = {
      save: editor.saveState,
      scope: editor.scopeId,
      issues: editor.issues.length,
      layout: editor.layoutRunning,
      undo: editor.undoLabel,
    };
    if (lines.length > 0) {
      setLog((current) => [...lines, ...current].slice(0, 80));
    }
  }, [editor]);

  const locate = (finding: Finding): void => {
    if (finding.netId !== null) {
      editor.setSelection({ blocks: [], net: finding.netId });
      editor.centerOnNet(finding.netId);
      return;
    }
    if (finding.blockId !== null) {
      editor.setSelection({ blocks: [finding.blockId], net: null });
      editor.centerOnBlock(finding.blockId);
    }
  };

  const startResize = (event: ReactPointerEvent<HTMLDivElement>): void => {
    event.preventDefault();
    const startY = event.clientY;
    const startHeight = height;
    const move = (moveEvent: PointerEvent): void => {
      const next = Math.min(520, Math.max(140, startHeight + (startY - moveEvent.clientY)));
      onHeightChange(next);
    };
    const stop = (): void => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  };

  const tabStatus: Record<DockTab, JSX.Element> = {
    problems:
      editor.issues.length === 0 ? (
        <CheckIcon size={12} className="ws-status-icon is-ok" />
      ) : editor.issueCounts.errors > 0 ? (
        <ErrorIcon size={12} className="ws-status-icon is-bad" />
      ) : (
        <AlertIcon size={12} className="ws-status-icon is-warn" />
      ),
    checks: failing === 0 ? <CheckIcon size={12} className="ws-status-icon is-ok" /> : <AlertIcon size={12} className="ws-status-icon is-warn" />,
    generation: <InfoIcon size={12} className="ws-status-icon is-muted" />,
    simulation: <PlayIcon size={12} className="ws-status-icon is-muted" />,
    synthesis: <WaveIcon size={12} className="ws-status-icon is-muted" />,
    history: <InfoIcon size={12} className="ws-status-icon is-muted" />,
    console: <TerminalIcon size={12} className="ws-status-icon is-muted" />,
    agent: <InfoIcon size={12} className="ws-status-icon is-muted" />,
  };

  return (
    <section className={`ws-dock${open ? " is-open" : ""}`} aria-label={t("dock.aria")} style={{ height: open ? height : undefined }}>
      {open ? <div className="ws-dock-resizer" role="separator" aria-orientation="horizontal" onPointerDown={startResize} /> : null}
      <div className="ws-dock-tabs" role="tablist" aria-label={t("dock.panelTabs")}>
        {TABS.map((entry, index) => {
          const count =
            entry.id === "problems"
              ? editor.issues.length
              : entry.id === "checks"
                ? failing
                : entry.id === "console"
                  ? log.length
                  : null;
          const label = t(entry.labelKey);
          return (
            <button
              key={entry.id}
              type="button"
              role="tab"
              aria-selected={open && tab === entry.id}
              tabIndex={open && tab !== entry.id ? -1 : 0}
              className={`ws-dock-tab${open && tab === entry.id ? " is-active" : ""}`}
              onClick={() => onTab(entry.id)}
              onKeyDown={(event) => {
                const target = tablistTarget(event.key, index, TABS.length);
                if (target === null) return;
                event.preventDefault();
                const next = TABS[target];
                if (next === undefined) return;
                onTab(next.id);
                const buttons = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]');
                buttons?.[target]?.focus();
              }}
              title={`${label}${count === null ? "" : ` (${count})`}`}
            >
              {tabStatus[entry.id]}
              <span>{label}</span>
              {count !== null && count > 0 ? <span className="ws-dock-count mono">{count}</span> : null}
            </button>
          );
        })}
        <div className="ws-dock-tabs-spacer" />
        <button
          type="button"
          className="ws-dock-close"
          aria-label={open ? t("dock.collapse") : t("dock.expand")}
          title={open ? t("dock.collapse") : t("dock.expand")}
          onClick={open ? onClose : () => onTab(tab)}
        >
          {open ? "▾" : "▴"}
        </button>
      </div>

      {open ? (
        <div className="ws-dock-body" role="tabpanel">
          {tab === "problems" ? (
            findings.length === 0 ? (
              <p className="muted ws-dock-note">No structural problems in this scope.</p>
            ) : (
              <ul className="ws-dock-list">
                {findings.map((finding) => (
                  <li key={finding.id}>
                    <button type="button" className="ws-dock-row" onClick={() => locate(finding)}>
                      {statusIcon(severityStatus(finding.severity))}
                      <span className="ws-dock-row-title">{issueTitle(finding.code)}</span>
                      <span className="ws-dock-row-detail">{finding.detail}</span>
                      <span className="muted ws-dock-row-type">{finding.code}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )
          ) : null}

          {tab === "checks" ? (
            <div className="ws-checks">
              <div className="ws-checks-col">
                <p className="ws-dock-subtitle">Checks</p>
                <ul className="ws-dock-list">
                  {checks.map((row) => (
                    <li key={row.id} className="ws-check-item">
                      {statusIcon(row.status)}
                      <div>
                        <p className="ws-dock-row-title">
                          {row.title}
                          <span className="muted"> · {row.count === 0 ? "passed" : `${row.count} issue(s)`}</span>
                        </p>
                        <p className="muted ws-dock-row-detail">{row.detail}</p>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="ws-checks-col">
                <p className="ws-dock-subtitle">Port widths</p>
                {widths.length === 0 ? (
                  <p className="muted ws-dock-note">No ports in this scope.</p>
                ) : (
                  <ul className="ws-dock-list">
                    {widths.map((row) => (
                      <li key={row.name} className={`ws-dock-row is-static${row.conflict ? " is-warn" : ""}`}>
                        <span className="mono ws-dock-row-title">{row.name}</span>
                        <span className="mono ws-dock-row-detail">{row.widths.map((width) => `${width}b`).join(" / ")}</span>
                        {row.conflict ? <span className="badge badge-warn">conflict</span> : null}
                      </li>
                    ))}
                  </ul>
                )}
                <p className="ws-dock-subtitle">Unconnected ports</p>
                {disconnected.length === 0 ? (
                  <p className="muted ws-dock-note">Every port in scope is connected.</p>
                ) : (
                  <ul className="ws-dock-list">
                    {disconnected.map((item) => (
                      <li key={item.blockId}>
                        <button
                          type="button"
                          className="ws-dock-row"
                          onClick={() => {
                            editor.setSelection({ blocks: [item.blockId], net: null });
                            editor.centerOnBlock(item.blockId);
                          }}
                        >
                          <InfoIcon size={13} className="ws-status-icon is-muted" />
                          <span className="ws-dock-row-title mono">{item.blockName}</span>
                          <span className="ws-dock-row-detail mono">{item.ports.join(", ")}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ) : null}

          {tab === "simulation" ? (
            simulationContent ?? <EmptyEvidence
              title="No simulation attached"
              detail="This canvas is a design draft. Cocotb/Verilator results only come from backend runs; nothing here is a pass or fail."
            />
          ) : null}

          {tab === "generation" ? generationContent ?? <p className="muted ws-dock-note">RTL generation is unavailable for this design authority.</p> : null}

          {tab === "synthesis" ? (
            synthesisContent ?? <EmptyEvidence
              title="No synthesis result"
              detail="Synthesis and backend evidence are produced by toolchain runs, not by the canvas."
            />
          ) : null}

          {tab === "history" ? (
            historyContent ?? <EmptyEvidence
              title="No run history attached"
              detail="Run history is available after this design is connected to a workspace revision."
            />
          ) : null}

          {tab === "console" ? (
            log.length === 0 ? (
              <p className="muted ws-dock-note">No editor events yet. Draft saves, scope changes and edits appear here.</p>
            ) : (
              <ol className="ws-log">
                {log.map((line, index) => (
                  <li key={`${line}-${index}`} className="mono ws-log-line">
                    <span className="ws-log-index">#{log.length - index}</span>
                    <span>{line}</span>
                  </li>
                ))}
              </ol>
            )
          ) : null}

          {tab === "agent" ? (
            <EmptyEvidence
              title="No agent activity"
              detail="Plan/verify/debug agent activity is recorded per backend run. Open a run to read its log."
            />
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
