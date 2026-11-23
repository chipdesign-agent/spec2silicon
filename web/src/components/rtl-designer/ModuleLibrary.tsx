/**
 * 模块库：只负责"把哪种块加进图"，不决定位置之外的任何语义。
 * I/O 引脚单独列出，因为输入引脚是源、输出引脚是汇，方向不能靠名字猜。
 */
import { MODULE_LIBRARY, type ModuleKind } from "../../lib/rtlDesign";

interface ModuleLibraryProps {
  onAdd: (kind: Exclude<ModuleKind, "io">) => void;
  onAddPin: (direction: "input" | "output") => void;
  onLoadTemplate: () => void;
  onClear: () => void;
  templateAvailable: boolean;
}

export function ModuleLibrary({
  onAdd,
  onAddPin,
  onLoadTemplate,
  onClear,
  templateAvailable,
}: ModuleLibraryProps) {
  return (
    <div className="designer-library">
      <p className="designer-section-title">Blocks</p>
      <ul className="designer-library-list">
        {MODULE_LIBRARY.map((entry) => (
          <li key={entry.kind}>
            <button type="button" className="designer-library-button" onClick={() => onAdd(entry.kind)}>
              <span>{entry.label}</span>
              <small className="muted">{entry.description}</small>
            </button>
          </li>
        ))}
      </ul>

      <p className="designer-section-title">Top-level pins</p>
      <div className="row">
        <button type="button" className="button" onClick={() => onAddPin("input")}>
          Input pin
        </button>
        <button type="button" className="button" onClick={() => onAddPin("output")}>
          Output pin
        </button>
      </div>

      <p className="designer-section-title">Draft</p>
      <div className="stack-tight">
        <button
          type="button"
          className="button"
          onClick={onLoadTemplate}
          disabled={!templateAvailable}
          title={
            templateAvailable
              ? "Replace this diagram with the fixed FIFO block template"
              : "No starter template is registered for this design"
          }
        >
          Load FIFO template
        </button>
        <button type="button" className="button" onClick={onClear}>
          Clear diagram
        </button>
      </div>
      <p className="muted designer-note">
        The template is a fixed block draft, not a model answer and not parsed from a run. Every
        block and wire here is user-authored.
      </p>
    </div>
  );
}
