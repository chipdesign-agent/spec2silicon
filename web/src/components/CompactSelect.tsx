/** 紧凑选择器：触发器省略长标签，菜单保留全文与键盘操作，不改变调用方数据。 */
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import "./CompactSelect.css";

export interface CompactOption { value: string; label: string; detail?: string; }
export function CompactSelect({ label, value, options, onChange, disabled = false }: {
  label: string; value: string; options: readonly CompactOption[]; onChange: (value: string) => void; disabled?: boolean;
}) {
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [position, setPosition] = useState({ left: 8, top: 52, width: 280, maxHeight: 300 });
  const selected = options.findIndex(item => item.value === value);
  const current = options[selected];
  const expanded = open && !disabled;
  useEffect(() => {
    setOpen(false);
  }, [value, disabled]);
  useEffect(() => {
    if (!expanded) return;
    const outside = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [expanded]);
  useEffect(() => {
    if (expanded) menu.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [active, expanded]);
  useLayoutEffect(() => {
    if (!expanded) return;
    function reposition() {
      const rect = trigger.current?.getBoundingClientRect();
      if (!rect) return;
      const width = Math.min(380, Math.max(280, rect.width), window.innerWidth - 16);
      const below = window.innerHeight - rect.bottom - 14;
      const above = below < 120 && rect.top > below;
      const maxHeight = Math.max(64, Math.min(380, window.innerHeight / 2, above ? rect.top - 14 : below));
      setPosition({ width, maxHeight, left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        top: above ? Math.max(8, rect.top - Math.min(menu.current?.scrollHeight ?? maxHeight, maxHeight) - 6) : rect.bottom + 6 });
    }
    reposition();
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
    return () => { window.removeEventListener("resize", reposition); window.removeEventListener("scroll", reposition, true); };
  }, [expanded]);
  function start() { setActive(Math.max(0, selected)); setOpen(true); }
  function commit(index: number) {
    const item = options[index];
    if (!item || disabled) return;
    setOpen(false);
    onChange(item.value);
    trigger.current?.focus();
  }
  function keyDown(event: KeyboardEvent) {
    if (disabled) return;
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      if (!expanded) { start(); return; }
      setActive(index => event.key === "Home" ? 0 : event.key === "End" ? options.length - 1
        : Math.max(0, Math.min(options.length - 1, index + (event.key === "ArrowDown" ? 1 : -1))));
    } else if (event.key === "Escape" && expanded) {
      event.preventDefault(); event.stopPropagation(); setOpen(false); trigger.current?.focus();
    } else if ((event.key === "Enter" || event.key === " ") && expanded) {
      event.preventDefault(); commit(active);
    } else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && expanded) {
      const match = options.findIndex((item, index) => index > active && item.label.toLocaleLowerCase().startsWith(event.key.toLocaleLowerCase()));
      const wrap = options.findIndex(item => item.label.toLocaleLowerCase().startsWith(event.key.toLocaleLowerCase()));
      if (match >= 0 || wrap >= 0) { event.preventDefault(); setActive(match >= 0 ? match : wrap); }
    }
  }
  return <div className="compact-select" ref={root} onKeyDown={keyDown} onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }}>
    <button type="button" className="compact-select-trigger" ref={trigger} role="combobox" aria-label={label}
      aria-expanded={expanded} aria-haspopup="listbox" aria-controls={`${id}-options`}
      aria-activedescendant={expanded ? `${id}-option-${active}` : undefined} disabled={disabled || options.length === 0}
      title={current ? [current.label, current.detail].filter(Boolean).join(" · ") : label}
      onClick={() => expanded ? setOpen(false) : start()}>
      <span className="compact-select-value">{current?.label ?? label}</span>
      <svg className="compact-select-caret" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor"
        strokeWidth="1.75" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
    </button>
    {expanded ? <div className="compact-select-menu" ref={menu} role="listbox" aria-label={label} id={`${id}-options`} style={position}>
      {options.map((item, index) => <div role="option" tabIndex={-1} key={item.value} id={`${id}-option-${index}`}
        aria-selected={item.value === value} className="compact-select-option" data-active={active === index}
        data-index={index} onMouseEnter={() => setActive(index)} onMouseDown={event => event.preventDefault()}
        onClick={() => commit(index)}>
        <span className="compact-select-option-copy"><span>{item.label}</span>{item.detail ? <small>{item.detail}</small> : null}</span>
        <svg className="compact-select-check" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor"
          strokeWidth="2" aria-hidden="true"><path d="m5 12 4 4 10-10" /></svg>
      </div>)}
    </div> : null}
  </div>;
}
