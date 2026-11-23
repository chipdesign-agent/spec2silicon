/**
 * 命令面板（Ctrl/Cmd+K）：可搜索、可键盘选择，只执行外部传进来的命令。
 *
 * 面板不管业务：命令列表由页面组装（加块/布局/导出/切换视图…），
 * 因此这里不读写 editor，也不会自己构造任何请求。
 * Esc 只关闭面板（D6 的第一优先级），输入框聚焦时画布快捷键不抢键。
 */
import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent } from "react";

export interface PaletteCommand {
  id: string;
  label: string;
  /** 右侧提示：快捷键或一句说明。 */
  hint?: string;
  /** 额外搜索词（kind、同义词），不显示。 */
  keywords?: string;
  run: () => void;
}

interface CommandPaletteProps {
  commands: readonly PaletteCommand[];
  onClose: () => void;
}

function matches(command: PaletteCommand, query: string): boolean {
  const haystack = `${command.label} ${command.keywords ?? ""}`.toLowerCase();
  return query
    .toLowerCase()
    .split(/\s+/)
    .filter((token) => token.length > 0)
    .every((token) => haystack.includes(token));
}

export function CommandPalette({ commands, onClose }: CommandPaletteProps): JSX.Element {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const filtered = useMemo(() => commands.filter((command) => matches(command, query)), [commands, query]);

  const runCommand = (command: PaletteCommand): void => {
    onClose();
    command.run();
  };

  const handleKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>): void => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((value) => (filtered.length === 0 ? 0 : (value + 1) % filtered.length));
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((value) => (filtered.length === 0 ? 0 : (value - 1 + filtered.length) % filtered.length));
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      const command = filtered[active];
      if (command !== undefined) {
        runCommand(command);
      }
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    }
  };

  return (
    <div
      className="blocks-palette-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="blocks-palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <input
          ref={inputRef}
          className="blocks-palette-input"
          aria-label="Search commands"
          placeholder="Type a command… (Esc to close)"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          onKeyDown={handleKeyDown}
        />
        {filtered.length === 0 ? (
          <p className="muted blocks-palette-empty">No matching command.</p>
        ) : (
          <ul className="blocks-palette-list" role="listbox" aria-label="Commands">
            {filtered.map((command, index) => (
              <li
                key={command.id}
                id={`palette-${command.id}`}
                role="option"
                aria-selected={index === active}
                className={`blocks-palette-item${index === active ? " is-active" : ""}`}
                onMouseEnter={() => setActive(index)}
                onClick={() => runCommand(command)}
              >
                <span>{command.label}</span>
                {command.hint === undefined ? null : <span className="blocks-palette-hint mono">{command.hint}</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
