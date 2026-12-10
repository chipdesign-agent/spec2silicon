/**
 * 结构画布的工作区外壳：左右栏折叠、右栏宽度、全屏。
 *
 * 两条硬约定：
 * 1. 偏好写不进 localStorage（隐私模式、配额满）时如实报告，不静默假装已记住。
 * 2. 浏览器没有暴露 Fullscreen API 时不得把「点了没反应」说成已进入全屏，
 *    只能把失败原因回给用户。
 */
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

const LAYOUT_KEY = "cda.canvas.shell";

export const RAIL_MIN_WIDTH = 240;
export const RAIL_MAX_WIDTH = 640;
export const RAIL_DEFAULT_WIDTH = 320;
export const RAIL_STEP = 24;

export function clampRailWidth(raw: number): number {
  // 只有 NaN 需要退回默认；±Infinity 交给 min/max 钉到两端，不丢掉“尽量宽/尽量窄”的意图。
  if (Number.isNaN(raw)) {
    return RAIL_DEFAULT_WIDTH;
  }
  return Math.min(RAIL_MAX_WIDTH, Math.max(RAIL_MIN_WIDTH, Math.round(raw)));
}

interface ShellLayout {
  explorerCollapsed: boolean;
  railCollapsed: boolean;
  railWidth: number;
}

const DEFAULT_LAYOUT: ShellLayout = { explorerCollapsed: false, railCollapsed: false, railWidth: RAIL_DEFAULT_WIDTH };

/** 只接受三个字段都合法的对象；坏数据按「没有偏好」处理，不做部分采纳。 */
function readStoredLayout(): ShellLayout | null {
  try {
    const raw = window.localStorage.getItem(LAYOUT_KEY);
    if (raw === null) {
      return null;
    }
    const parsed: unknown = JSON.parse(raw);
    if (typeof parsed !== "object" || parsed === null) {
      return null;
    }
    const { explorerCollapsed, railCollapsed, railWidth } = parsed as Partial<ShellLayout>;
    if (typeof explorerCollapsed !== "boolean" || typeof railCollapsed !== "boolean" || typeof railWidth !== "number") {
      return null;
    }
    return { explorerCollapsed, railCollapsed, railWidth: clampRailWidth(railWidth) };
  } catch {
    return null;
  }
}

export function useCanvasShell() {
  const [layout, setLayout] = useState<ShellLayout>(() => readStoredLayout() ?? DEFAULT_LAYOUT);
  const [remembered, setRemembered] = useState(true);
  const first = useRef(true);

  // 首次挂载不写盘：只是读偏好，不该凭空造一个键；用户真的动过之后才持久化。
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    try {
      window.localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
      setRemembered(true);
    } catch {
      setRemembered(false);
    }
  }, [layout]);

  const toggleExplorer = useCallback((): void => {
    setLayout((current) => ({ ...current, explorerCollapsed: !current.explorerCollapsed }));
  }, []);
  const toggleRail = useCallback((): void => {
    setLayout((current) => ({ ...current, railCollapsed: !current.railCollapsed }));
  }, []);
  const setRailWidth = useCallback((width: number): void => {
    setLayout((current) => {
      const next = clampRailWidth(width);
      return current.railWidth === next ? current : { ...current, railWidth: next };
    });
  }, []);
  const resetLayout = useCallback((): void => {
    setLayout(DEFAULT_LAYOUT);
  }, []);

  const nudgeRail = useCallback((delta: number): void => {
    setLayout((current) => ({ ...current, railWidth: clampRailWidth(current.railWidth + delta) }));
  }, []);

  return {
    ...layout,
    remembered,
    toggleExplorer,
    toggleRail,
    setRailWidth,
    nudgeRail,
    resetLayout,
    railDirty: layout.railWidth !== RAIL_DEFAULT_WIDTH,
  };
}

/**
 * 全屏工作区。状态只认 `document.fullscreenElement`，不认「我调用过 API」。
 *
 * jsdom 与禁用全屏的浏览器都拿不到 requestFullscreen；此时点击只报告不可用，
 * active 保持 false。
 */
export function useFullscreenWorkspace(target: RefObject<HTMLElement | null>) {
  const [active, setActive] = useState(false);

  useEffect(() => {
    const sync = (): void => setActive(document.fullscreenElement !== null);
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);

  async function toggle(): Promise<string> {
    const node = target.current;
    if (node === null) {
      return "The workspace is not mounted, so it cannot be shown full screen.";
    }
    if (typeof node.requestFullscreen !== "function" || typeof document.exitFullscreen !== "function") {
      return "This browser does not expose the Fullscreen API, so the workspace stays docked.";
    }
    try {
      if (document.fullscreenElement === null) {
        await node.requestFullscreen();
        setActive(document.fullscreenElement !== null);
        return document.fullscreenElement !== null
          ? "The workspace is full screen. Press Escape to dock it again."
          : "The browser refused full screen; the workspace stays docked.";
      }
      await document.exitFullscreen();
      setActive(document.fullscreenElement !== null);
      return "The workspace is docked again.";
    } catch {
      // 用户手势缺失或被策略拒绝：保持非全屏，绝不假装成功。
      setActive(document.fullscreenElement !== null);
      return "Full screen was refused by the browser; the workspace stays docked.";
    }
  }

  return { active, toggle };
}
