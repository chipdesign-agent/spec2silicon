import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import { useT, useI18n } from "../i18n/I18nContext";
import "./AssistantDrawer.css";

export type AssistantIntent = "explain" | "change";

export function AssistantDrawer({ id, open, title, onClose, children }: {
  id?: string;
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const t = useT();
  const headingId = useId();
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    const element = panel.current;
    if (!element || !open) return;
    const opener = document.activeElement;
    const composer = element.querySelector<HTMLElement>("[data-assistant-composer] textarea:not([disabled])");
    (composer ?? element.querySelector<HTMLElement>("[data-assistant-close]"))?.focus();
    return () => {
      if (element.contains(document.activeElement) && opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [open]);

  return <aside id={id} ref={panel} className="assistant-drawer" hidden={!open} aria-labelledby={headingId}
    onKeyDown={(event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && event.target instanceof HTMLTextAreaElement) {
        event.preventDefault();
        event.target.form?.requestSubmit();
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }
    }}>
    <div className="assistant-sheet">
      <header className="assistant-header">
        <h2 id={headingId}>{title}</h2>
        <button type="button" className="button small" data-assistant-close
          aria-label={t("common.close")} onClick={onClose}>×</button>
      </header>
      {children}
    </div>
  </aside>;
}

// Only chooses a preview endpoint. Execution always requires separate confirmation.
export function inferIntent(text: string): AssistantIntent {
  if (/不要|别改|仅分析|只看|只解释|如何|为什么|怎么|能否解释|^分析|^检查|\b(?:why|how|explain|do not|don't|without changing)\b/i.test(text)) return "explain";
  return /优化|调整|修改|修复|改成|改为|降低|减少|增加|添加|新增|生成|设计一个|替换|移除|删除|移动|改善|\b(?:optimi[sz]e|improve|fix|move|modify|change|reduce|increase|add|create|generate|build|remove|replace|update|reroute|adjust|set)\b/i.test(text)
    ? "change" : "explain";
}

// Continue only from the active reply. Collapsed history is never replayed.
export function followUp(text: string, summary: string | undefined, limit: number) {
  if (!summary || text.includes(summary) ||
      !/上面|上一|刚才|这个|那[个么]|继续|按此|据此|方案|为什么|具体|展开|\b(?:it|this|that|these|those|continue|why|above|previous)\b/i.test(text)) return text;
  const prefix = "\n\nPrevious Copilot summary (context only): ";
  const space = limit - text.length - prefix.length;
  return space < 32 ? text : text + prefix + summary.slice(0, Math.min(320, space));
}

type Turn = { question: string; summary: string; scope: string };

export function useCopilot() {
  const [question, setQuestion] = useState("");
  const [override, setIntent] = useState<AssistantIntent | null>(null);
  const [history, setHistory] = useState<Turn[]>([]);
  function remember(turn: Turn) {
    setHistory(prev => [...prev.slice(-11), turn]);
  }
  return { question, setQuestion, intent: override ?? inferIntent(question), override, setIntent, history, remember };
}

// Scroll the transcript only. Canvas and workbench positions must stay put.
export function revealReply(node: HTMLElement | null) {
  const scroll = node?.closest(".assistant-scroll");
  if (node && scroll) scroll.scrollTop += node.getBoundingClientRect().top - scroll.getBoundingClientRect().top - 12;
}

export function CopilotHistory({ turns }: { turns: Turn[] }) {
  return <>{turns.map(({question, summary, scope}, i) =>
    <details key={i} className="copilot-turn">
      <summary>{question}</summary><small className="muted">{scope}</small><p>{summary}</p>
    </details>)}</>;
}

export function CopilotActions({ session, review, disabled }: {
  session: ReturnType<typeof useCopilot>; review: string; disabled?: boolean;
}) {
  const t = useT();
  const zh = useI18n().lang === "zh";
  return <div className="copilot-actions" role="group" aria-label={t("assistant.intent")}>
    <button type="button" className="button small" disabled={disabled} onClick={() => {
      session.setIntent(null);
      session.setQuestion(review);
    }}>{zh ? "检查当前范围" : "Review scope"}</button>
    {(["explain", "change"] as const).map(action =>
      <button key={action} type="button" className="button small" disabled={disabled}
        aria-pressed={session.override === action}
        onClick={() => session.setIntent(session.override === action ? null : action)}>
        {t(action === "change" ? "assistant.change" : "assistant.explain")}
      </button>)}
  </div>;
}
