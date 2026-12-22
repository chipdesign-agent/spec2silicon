/**
 * 单文件 VCD 波形渲染：Canvas 绘制，固定时间窗（按时间点个数），只画窗口内的变化。
 * 信号数与变化点的上限在解析阶段已经生效，本组件不再二次截断。
 *
 * 游标读取的是 dump 里的原始时间。服务端只确认"采集到了波形"，
 * 没有验证失败 cycle 与时间轴的对应关系，因此这里不把游标标成失败点。
 *
 * 信号名由 canvas 的 fillText 画出，没有 DOM 节点，所以"点信号"必须按坐标命中：
 * 左侧标签区点击选中整行（高亮行本身与工具栏），右侧画布点击仍然是放游标。
 */
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MouseEvent as ReactMouseEvent,
} from "react";

import type { SignalLinking } from "../lib/signalLines";
import {
  DEFAULT_WINDOW_STEPS,
  WINDOW_STEP_CHOICES,
  bitsAt,
  busLabel,
  filterByScope,
  filterSignals,
  nearestTimeIndex,
  scopeGroups,
  sliceWindow,
  stepTime,
  timeAtX,
  valuesAt,
  type VcdTrace,
  type VcdTransition,
} from "../lib/vcd";

const LABEL_W = 190;
const ROW_H = 20;
const ROW_GAP = 3;
const HEADER_H = 24;
const PAD_RIGHT = 12;
const TICK_COUNT = 5;

function cssVar(name: string, fallback: string): string {
  if (typeof window === "undefined") {
    return fallback;
  }
  const value = window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value === "" ? fallback : value;
}

function fitText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string {
  if (ctx.measureText(text).width <= maxWidth) {
    return text;
  }
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(`${text.slice(0, mid)}…`).width <= maxWidth) {
      lo = mid;
    } else {
      hi = mid - 1;
    }
  }
  return `${text.slice(0, lo)}…`;
}

/** 画一段总线：矩形 + 两端斜边，宽度足够时在中间写值。 */
function drawBusSegment(
  ctx: CanvasRenderingContext2D,
  x0: number,
  x1: number,
  bits: string,
  top: number,
  bottom: number,
  stroke: string,
): void {
  const left = x0 + 1;
  const right = x1;
  if (right - left < 3) {
    return;
  }
  const skew = Math.min(4, (right - left) / 3);
  ctx.beginPath();
  ctx.moveTo(left + skew, top);
  ctx.lineTo(right, top);
  ctx.lineTo(right, bottom);
  ctx.lineTo(left + skew, bottom);
  ctx.lineTo(left, (top + bottom) / 2);
  ctx.closePath();
  ctx.globalAlpha = 0.12;
  ctx.fillStyle = stroke;
  ctx.fill();
  ctx.globalAlpha = 1;
  ctx.strokeStyle = stroke;
  ctx.lineWidth = 1;
  ctx.stroke();

  const label = busLabel(bits);
  if (right - left > ctx.measureText(label).width + 14) {
    ctx.fillStyle = stroke;
    ctx.textAlign = "center";
    ctx.fillText(label, (left + right) / 2, (top + bottom) / 2 + 4);
    ctx.textAlign = "left";
  }
}

export interface VcdWaveformProps {
  trace: VcdTrace;
  initialSignal?: string;
  /**
   * 信号联动句柄。不传时组件自己保存选中项（独立预览、测试场景），
   * 传了就以外部为准，保证 URL 是唯一事实来源。
   */
  linking?: SignalLinking;
}

export function VcdWaveform({ trace, linking, initialSignal }: VcdWaveformProps) {
  const initial = initialSignal && trace.signals.filter(item => item.name === initialSignal).length === 1 ? initialSignal : null;
  const [startIdx, setStartIdx] = useState(0);
  const [stepCount, setStepCount] = useState<number>(DEFAULT_WINDOW_STEPS);
  const [width, setWidth] = useState(900);
  const [query, setQuery] = useState(initial ?? "");
  const [scope, setScope] = useState<string | null>(null);
  const [cursorT, setCursorT] = useState<number | null>(null);
  const [localSelection, setLocalSelection] = useState<string | null>(initial);
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const selected = linking ? linking.selected : localSelection;
  const select = (name: string | null) => {
    setLocalSelection(name);
    linking?.onSelect(name);
  };

  useEffect(() => {
    const host = hostRef.current;
    if (!host) {
      return;
    }
    const update = () => setWidth(Math.max(320, host.clientWidth));
    update();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", update);
      return () => window.removeEventListener("resize", update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(host);
    return () => observer.disconnect();
  }, []);

  // 查询与 scope 只改变可见行，不重新解析 trace。scope 取信号名最内层前缀，
  // 与 VCD 的模块层级一致；不合并、不重排，保持文件里的声明顺序。
  const scopes = useMemo(() => scopeGroups(trace.signals), [trace]);
  const signals = useMemo(
    () => filterByScope(filterSignals(trace.signals, query), scope),
    [trace, query, scope],
  );
  const win = useMemo(() => sliceWindow(trace, startIdx, stepCount), [trace, startIdx, stepCount]);
  // 选中项只影响高亮与联动，不改变可见信号集合；被过滤掉时工具栏会显式提示。
  const selectedIndex = useMemo(
    () => (selected === null ? -1 : signals.findIndex((signal) => signal.name === selected)),
    [signals, selected],
  );
  const maxStart = Math.max(0, trace.timeAxis.length - stepCount);
  const height = HEADER_H + signals.length * (ROW_H + ROW_GAP) + 10;

  // 值表只反映可见信号，避免过滤后仍显示无关行。
  const values = useMemo(
    () => (cursorT === null ? [] : valuesAt(trace, cursorT, signals)),
    [trace, cursorT, signals],
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return;
    }

    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const textColor = cssVar("--text", "#1c2128");
    const mutedColor = cssVar("--text-muted", "#5c6673");
    const borderColor = cssVar("--border", "#d8dde5");
    const waveColor = cssVar("--accent", "#1f6feb");
    const cursorColor = cssVar("--warn-fg", "#b45309");

    const plotX = LABEL_W;
    const plotW = Math.max(40, width - LABEL_W - PAD_RIGHT);
    const span = win.t1 - win.t0;
    const xOf = (t: number) => plotX + ((t - win.t0) / span) * plotW;

    ctx.font = "11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
    ctx.lineWidth = 1;

    // 时间刻度
    ctx.strokeStyle = borderColor;
    ctx.fillStyle = mutedColor;
    ctx.textAlign = "center";
    for (let i = 0; i < TICK_COUNT; i += 1) {
      const ratio = i / (TICK_COUNT - 1);
      const x = plotX + ratio * plotW;
      ctx.beginPath();
      ctx.moveTo(x, HEADER_H - 6);
      ctx.lineTo(x, height - 6);
      ctx.strokeStyle = borderColor;
      ctx.globalAlpha = 0.35;
      ctx.stroke();
      ctx.globalAlpha = 1;
      const t = win.t0 + ratio * span;
      ctx.fillText(String(Math.round(t)), Math.min(width - 20, Math.max(plotX + 18, x)), 12);
    }
    ctx.textAlign = "left";

    if (signals.length === 0) {
      ctx.fillStyle = mutedColor;
      const emptyText =
        scope !== null && query.trim() === ""
          ? "No signal in this scope."
          : "No signal matches the filter.";
      ctx.fillText(emptyText, plotX + 6, HEADER_H + 18);
      return;
    }
    if (win.times.length === 0) {
      ctx.fillStyle = mutedColor;
      ctx.fillText("No signal value changes inside this window.", plotX + 6, HEADER_H + 18);
      return;
    }

    const drawBitTrace = (list: readonly VcdTransition[], top: number) => {
      const hi = top + 4;
      const lo = top + ROW_H - 4;
      let prevBits = bitsAt(list, win.t0);
      ctx.beginPath();
      ctx.moveTo(xOf(win.t0), prevBits === "1" ? hi : lo);
      for (const item of list) {
        if (item.t <= win.t0) {
          continue;
        }
        if (item.t > win.t1) {
          break;
        }
        const x = xOf(item.t);
        ctx.lineTo(x, prevBits === "1" ? hi : lo);
        if (item.bits === "0" || item.bits === "1") {
          ctx.lineTo(x, item.bits === "1" ? hi : lo);
        }
        prevBits = item.bits;
      }
      ctx.lineTo(xOf(win.t1), prevBits === "1" ? hi : lo);
      ctx.strokeStyle = waveColor;
      ctx.stroke();
    };

    const drawBusTrace = (list: readonly VcdTransition[], top: number) => {
      const busTop = top + 3;
      const busBottom = top + ROW_H - 3;
      let prevBits = bitsAt(list, win.t0);
      let prevX = xOf(win.t0);
      for (const item of list) {
        if (item.t <= win.t0) {
          continue;
        }
        if (item.t > win.t1) {
          break;
        }
        const x = xOf(item.t);
        drawBusSegment(ctx, prevX, x, prevBits, busTop, busBottom, waveColor);
        prevBits = item.bits;
        prevX = x;
      }
      drawBusSegment(ctx, prevX, xOf(win.t1), prevBits, busTop, busBottom, waveColor);
    };

    // 选中行先铺底：底色画在波形下面，不挡住跳变沿。
    if (selectedIndex >= 0) {
      const top = HEADER_H + selectedIndex * (ROW_H + ROW_GAP);
      ctx.globalAlpha = 0.08;
      ctx.fillStyle = waveColor;
      ctx.fillRect(0, top - 1, width, ROW_H + 2);
      ctx.globalAlpha = 1;
      ctx.fillStyle = waveColor;
      ctx.fillRect(0, top - 1, 3, ROW_H + 2);
    }

    signals.forEach((signal, index) => {
      const top = HEADER_H + index * (ROW_H + ROW_GAP);
      ctx.fillStyle = index === selectedIndex ? waveColor : textColor;
      ctx.fillText(fitText(ctx, signal.name, LABEL_W - 12), 4, top + ROW_H / 2 + 4);
      if (signal.isBus) {
        drawBusTrace(trace.transitions.get(signal.id) ?? [], top);
      } else {
        drawBitTrace(trace.transitions.get(signal.id) ?? [], top);
      }
    });

    // 游标画在波形之上；只在窗口内可见时才画线，避免出现"线在屏幕外"的错觉。
    if (cursorT !== null && cursorT >= win.t0 && cursorT <= win.t1) {
      const x = xOf(cursorT);
      ctx.save();
      ctx.strokeStyle = cursorColor;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(x, HEADER_H - 8);
      ctx.lineTo(x, height - 4);
      ctx.stroke();
      ctx.restore();

      ctx.beginPath();
      ctx.moveTo(x - 4, HEADER_H - 13);
      ctx.lineTo(x + 4, HEADER_H - 13);
      ctx.lineTo(x, HEADER_H - 5);
      ctx.closePath();
      ctx.fillStyle = cursorColor;
      ctx.fill();
    }
  }, [trace, win, width, height, signals, cursorT, scope, query, selectedIndex]);

  const placeCursor = (t: number) => {
    const index = nearestTimeIndex(trace.timeAxis, t);
    if (index >= 0) {
      setCursorT(trace.timeAxis[index] ?? null);
    }
  };

  const findInRtl = linking?.onFindInRtl;

  const handlePlotClick = (event: ReactMouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return;
    }
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      return;
    }
    // rect 与 state 尺寸可能不同（DPR / 布局），先换算回绘图用的 CSS 像素。
    const x = ((event.clientX - rect.left) / rect.width) * width;
    const y = ((event.clientY - rect.top) / rect.height) * height;
    if (x < LABEL_W) {
      // 标签区命中整行：选中/取消同一个信号，不移动游标。
      const row = Math.floor((y - HEADER_H) / (ROW_H + ROW_GAP));
      const hit = row >= 0 ? signals[row] : undefined;
      if (hit) {
        select(hit.name === selected ? null : hit.name);
      }
      return;
    }
    const plotW = Math.max(40, width - LABEL_W - PAD_RIGHT);
    placeCursor(timeAtX(x, LABEL_W, plotW, win.t0, win.t1));
  };

  const handleKeyDown = (event: ReactKeyboardEvent<HTMLCanvasElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
      return;
    }
    event.preventDefault();
    const from = cursorT ?? win.t0;
    const next = stepTime(trace.timeAxis, from, event.key === "ArrowRight" ? 1 : -1);
    if (next === null) {
      return;
    }
    setCursorT(next);
    // 游标移出窗口时跟随平移，避免"按了方向键但看不见"。
    const index = nearestTimeIndex(trace.timeAxis, next);
    if (index < startIdx || index >= startIdx + stepCount) {
      setStartIdx(Math.min(Math.max(0, index - Math.floor(stepCount / 2)), maxStart));
    }
  };

  return (
    <div className="waveform" ref={hostRef}>
      <div className="row toolbar waveform-controls">
        <label>
          Window{" "}
          <select
            value={stepCount}
            onChange={(event) => {
              setStepCount(Number.parseInt(event.target.value, 10));
              setStartIdx(0);
            }}
          >
            {WINDOW_STEP_CHOICES.map((choice) => (
              <option key={choice} value={choice}>
                {choice} time points
              </option>
            ))}
          </select>
        </label>
        <label className="waveform-slider">
          Start{" "}
          <input
            type="range"
            min={0}
            max={maxStart}
            step={1}
            value={Math.min(startIdx, maxStart)}
            onChange={(event) => setStartIdx(Number.parseInt(event.target.value, 10))}
          />
        </label>
        <label className="grow">
          Filter{" "}
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="signal name"
            aria-label="Filter signals"
          />
        </label>
        <span className="muted mono">
          t={win.t0}..{win.t1} {trace.timescale}
        </span>
        <span className="muted">
          {signals.length} of {trace.signals.length} signals · {trace.timeAxis.length} time points
        </span>
        <span className="muted mono">
          cursor {cursorT === null ? "—" : `t=${cursorT}`}
        </span>
        {cursorT === null ? null : (
          <button type="button" className="link-button" onClick={() => setCursorT(null)}>
            Clear cursor
          </button>
        )}
        {selected === null ? null : (
          <>
            <span className="badge badge-info" title="Selected signal from the dump">
              sel <span className="mono">{selected}</span>
            </span>
            {selectedIndex < 0 ? (
              <span className="muted">
                {trace.signals.some((signal) => signal.name === selected)
                  ? "The selected signal is hidden by the current filter."
                  : "This dump does not declare the selected signal."}
              </span>
            ) : null}
            {findInRtl ? (
              <button
                type="button"
                className="link-button"
                title="Search the RTL source for a line that declares this name"
                onClick={() => findInRtl(selected)}
              >
                Find in RTL
              </button>
            ) : null}
            <button type="button" className="link-button" onClick={() => select(null)}>
              Clear selection
            </button>
          </>
        )}
      </div>

      <div className="row waveform-scopes" role="group" aria-label="Filter by scope">
        <button
          type="button"
          className={`scope-chip${scope === null ? " is-active" : ""}`}
          aria-pressed={scope === null}
          onClick={() => setScope(null)}
        >
          All <span className="muted">{trace.signals.length}</span>
        </button>
        {scopes.map((item) => {
          const active = scope === item.scope;
          return (
            <button
              key={item.scope === "" ? "(top level)" : item.scope}
              type="button"
              className={`scope-chip${active ? " is-active" : ""}`}
              aria-pressed={active}
              onClick={() => setScope(active ? null : item.scope)}
            >
              <span className="mono">{item.scope === "" ? "(top level)" : item.scope}</span>{" "}
              <span className="muted">{item.count}</span>
            </button>
          );
        })}
      </div>

      {trace.signalsTruncated ? (
        <p className="badge badge-warn">
          Signal list truncated at {trace.signals.length} of {trace.totalSignals} declared signals.
        </p>
      ) : null}
      {trace.transitionsTruncated ? (
        <p className="badge badge-warn">
          Value changes truncated at the parser limit; only the first window of the dump is shown.
        </p>
      ) : null}

      <canvas
        ref={canvasRef}
        className="waveform-canvas"
        role="img"
        aria-label="VCD waveform"
        tabIndex={0}
        title="Click a signal label to select it; click the plot to place a cursor; arrow keys step one time point"
        onClick={handlePlotClick}
        onKeyDown={handleKeyDown}
      />

      <div className="waveform-values">
        <div className="row">
          <strong>
            Values at {cursorT === null ? "—" : `t=${cursorT} ${trace.timescale}`}
          </strong>
          <span className="muted">
            Raw dump times only. The service does not verify how failure cycles map to dump time,
            so this cursor is never labelled as a failure point.
          </span>
        </div>
        {cursorT === null ? (
          <p className="muted">
            Click the plot, or focus it and press the arrow keys, to read every visible signal at a
            single time point.
          </p>
        ) : (
          <div className="waveform-values-scroll">
            <table className="table table-tight">
              <thead>
                <tr>
                  <th>Signal</th>
                  <th>Value</th>
                </tr>
              </thead>
              <tbody>
                {values.map((value, index) => (
                  <tr key={`${value.name}-${index}`}>
                    <td className="mono">{value.name}</td>
                    <td className="mono">{value.label}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
