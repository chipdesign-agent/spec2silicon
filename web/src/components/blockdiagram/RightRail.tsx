/**
 * 右侧栏显示 Inspector，并为 AI 助手提供独立入口。
 *
 * - 未选中对象时 Inspector 给出当前设计概览（真实的块/线/问题计数）；
 * - Local Checks 不在这里：它在底部工作区，避免和属性编辑抢竖向空间；
 * - 折叠后收成图标条，点哪个图标就展开到哪个 Tab。
 */
import { scopeStats } from "../../lib/blockdiagram/analysis";
import { useT } from "../../i18n/I18nContext";
import { BlockInspector } from "./BlockInspector";
import type { BlockEditor } from "./useBlockEditor";
import { InfoIcon, PanelRightIcon, SparkleIcon } from "./icons";

interface RightRailProps {
  editor: BlockEditor;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onAskAi: () => void;
}

function InspectorOverview({ editor }: { editor: BlockEditor }): JSX.Element {
  const stats = scopeStats(editor.doc, editor.scopeId, editor.issues);
  return (
    <div className="ws-overview">
      <p className="ws-panel-title">Design overview</p>
      <dl className="ws-stat-grid">
        <div>
          <dt>Blocks</dt>
          <dd className="mono">{stats.blocks}</dd>
        </div>
        <div>
          <dt>Nets</dt>
          <dd className="mono">{stats.nets}</dd>
        </div>
        <div>
          <dt>Registers</dt>
          <dd className="mono">{stats.registers}</dd>
        </div>
        <div>
          <dt>Memory</dt>
          <dd className="mono">{stats.memories}</dd>
        </div>
        <div>
          <dt>Counters</dt>
          <dd className="mono">{stats.counters}</dd>
        </div>
        <div>
          <dt>Problems</dt>
          <dd className={`mono${stats.errors > 0 ? " is-bad" : ""}`}>{stats.errors + stats.warnings}</dd>
        </div>
      </dl>
      <p className="muted ws-ai-note">
        Select a block or a net to edit its properties. Double-click a block with a subgraph to edit inside it.
      </p>
    </div>
  );
}

export function RightRail({ editor, collapsed, onToggleCollapse, onAskAi }: RightRailProps): JSX.Element {
  const t = useT();
  if (collapsed) {
    return (
      <aside className="ws-side-panel ws-rail is-collapsed" aria-label={t("rail.aria")}>
        <button
          type="button"
          className="ws-panel-toggle"
          aria-label={t("rail.inspector")}
          title={t("rail.expand")}
          onClick={onToggleCollapse}
        >
          <PanelRightIcon size={14} />
        </button>
        <button
          type="button"
          className="ws-tool"
          aria-label={t("rail.ai")}
          title={t("rail.ai")}
          onClick={onAskAi}
        >
          <SparkleIcon />
        </button>
      </aside>
    );
  }

  const empty = editor.selectedBlocks.length === 0 && editor.selectedNet === null;

  return (
    <aside className="ws-side-panel ws-rail" aria-label={t("rail.aria")}>
      <div className="ws-rail-tabs">
        <span className="ws-rail-tab is-active">
          <InfoIcon size={13} />
          <span>{t("rail.inspector")}</span>
        </span>
        <button
          type="button"
          className="ws-rail-tab"
          onClick={onAskAi}
        >
          <SparkleIcon size={13} />
          <span>{t("rail.ai")}</span>
        </button>
        <button
          type="button"
          className="ws-panel-toggle ws-rail-toggle"
          aria-label={t("rail.collapse")}
          title={t("rail.collapse")}
          onClick={onToggleCollapse}
        >
          <PanelRightIcon size={14} />
        </button>
      </div>

      <div className="ws-rail-body">
        {empty ? <InspectorOverview editor={editor} /> : <BlockInspector editor={editor} />}
      </div>
    </aside>
  );
}
