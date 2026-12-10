/**
 * 右侧栏：Inspector 与 AI Assistant 两个 Tab，各自占满整栏高度。
 *
 * - 未选中对象时 Inspector 给出当前设计概览（真实的块/线/问题计数）；
 * - Local Checks 不在这里：它在底部工作区，避免和属性编辑抢竖向空间；
 * - 折叠后收成图标条，点哪个图标就展开到哪个 Tab。
 */
import { scopeStats } from "../../lib/blockdiagram/analysis";
import type { CanvasAdvice, CanvasAdviceRequest } from "../../api/canvasAdvice";
import { BlockInspector } from "./BlockInspector";
import { AiAssistant } from "./AiAssistant";
import type { BlockEditor } from "./useBlockEditor";
import { InfoIcon, PanelRightIcon, SparkleIcon } from "./icons";

export type RailTab = "inspector" | "ai";

interface RightRailProps {
  editor: BlockEditor;
  tab: RailTab;
  onTabChange: (tab: RailTab) => void;
  collapsed: boolean;
  onToggleCollapse: () => void;
  aiFocus: number;
  requestAdvice: (request: CanvasAdviceRequest) => Promise<CanvasAdvice>;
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

export function RightRail({ editor, tab, onTabChange, collapsed, onToggleCollapse, aiFocus, requestAdvice }: RightRailProps): JSX.Element {
  if (collapsed) {
    return (
      <aside className="ws-panel ws-rail is-collapsed" aria-label="Inspector and AI assistant">
        <button
          type="button"
          className="ws-panel-toggle"
          aria-label="Expand inspector"
          title="Expand the inspector"
          onClick={() => {
            onToggleCollapse();
            onTabChange("inspector");
          }}
        >
          <PanelRightIcon size={14} />
        </button>
        <button
          type="button"
          className="ws-tool"
          aria-label="Expand AI assistant"
          title="AI assistant"
          onClick={() => {
            onToggleCollapse();
            onTabChange("ai");
          }}
        >
          <SparkleIcon />
        </button>
      </aside>
    );
  }

  const empty = editor.selectedBlocks.length === 0 && editor.selectedNet === null;

  return (
    <aside className="ws-panel ws-rail" aria-label="Inspector and AI assistant">
      <div className="ws-rail-tabs" role="tablist" aria-label="Right panel">
        <button
          type="button"
          role="tab"
          aria-selected={tab === "inspector"}
          className={`ws-rail-tab${tab === "inspector" ? " is-active" : ""}`}
          onClick={() => onTabChange("inspector")}
        >
          <InfoIcon size={13} />
          <span>Inspector</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "ai"}
          className={`ws-rail-tab${tab === "ai" ? " is-active" : ""}`}
          onClick={() => onTabChange("ai")}
        >
          <SparkleIcon size={13} />
          <span>AI Assistant</span>
        </button>
        <button
          type="button"
          className="ws-panel-toggle ws-rail-toggle"
          aria-label="Collapse inspector"
          title="Collapse the right panel"
          onClick={onToggleCollapse}
        >
          <PanelRightIcon size={14} />
        </button>
      </div>

      <div className="ws-rail-body">
        {tab === "inspector" ? (
          // 空选时只给概览；BlockInspector 自带空态提示，两者同时渲染会重复两段说明。
          empty ? <InspectorOverview editor={editor} /> : <BlockInspector editor={editor} />
        ) : (
          <AiAssistant editor={editor} focusSignal={aiFocus} requestAdvice={requestAdvice} />
        )}
      </div>
    </aside>
  );
}
