/**
 * CSS color parser for WebGL / 3D renderers.
 *
 * Converts CSS palette strings (hex, rgb/rgba, system colors) into normalized
 * [r, g, b, a] tuples in 0..1 without hardcoding theme hex literals into components.
 */
export type RgbaColor = readonly [number, number, number, number];

const SYSTEM_COLOR_FALLBACKS: Record<string, RgbaColor> = {
  canvas: [0.09, 0.11, 0.15, 1],
  canvastext: [0.92, 0.94, 0.97, 1],
  graytext: [0.58, 0.63, 0.71, 1],
  highlight: [0.23, 0.51, 0.96, 1],
  buttonface: [0.15, 0.18, 0.24, 1],
  transparent: [0, 0, 0, 0],
};

let probeContext: CanvasRenderingContext2D | null | undefined;
const colorCache = new Map<string, RgbaColor>();

function clamp01(value: number): number {
  return Math.max(0, Math.min(1, value));
}

function parseHex(raw: string): RgbaColor | null {
  const hex = raw.slice(1);
  if (hex.length === 3 || hex.length === 4) {
    const r = Number.parseInt(hex[0]! + hex[0]!, 16);
    const g = Number.parseInt(hex[1]! + hex[1]!, 16);
    const b = Number.parseInt(hex[2]! + hex[2]!, 16);
    const a = hex.length === 4 ? Number.parseInt(hex[3]! + hex[3]!, 16) : 255;
    if ([r, g, b, a].some(Number.isNaN)) return null;
    return [r / 255, g / 255, b / 255, a / 255];
  }
  if (hex.length === 6 || hex.length === 8) {
    const r = Number.parseInt(hex.slice(0, 2), 16);
    const g = Number.parseInt(hex.slice(2, 4), 16);
    const b = Number.parseInt(hex.slice(4, 6), 16);
    const a = hex.length === 8 ? Number.parseInt(hex.slice(6, 8), 16) : 255;
    if ([r, g, b, a].some(Number.isNaN)) return null;
    return [r / 255, g / 255, b / 255, a / 255];
  }
  return null;
}

function parseRgbFunc(raw: string): RgbaColor | null {
  const match = /^rgba?\(([^)]+)\)$/i.exec(raw);
  if (!match?.[1]) return null;
  const parts = match[1].replace(/\//g, " ").split(/[\s,]+/).filter(Boolean);
  if (parts.length < 3) return null;
  const ch = (token: string): number => {
    if (token.endsWith("%")) {
      return clamp01(Number.parseFloat(token) / 100);
    }
    return clamp01(Number.parseFloat(token) / 255);
  };
  const r = ch(parts[0]!);
  const g = ch(parts[1]!);
  const b = ch(parts[2]!);
  let a = 1;
  if (parts[3] !== undefined) {
    a = parts[3].endsWith("%")
      ? clamp01(Number.parseFloat(parts[3]) / 100)
      : clamp01(Number.parseFloat(parts[3]));
  }
  if ([r, g, b, a].some(Number.isNaN)) return null;
  return [r, g, b, a];
}

function resolveViaCanvas(raw: string): RgbaColor | null {
  if (typeof document === "undefined") return null;
  if (probeContext === undefined) {
    try {
      const canvas = document.createElement("canvas");
      canvas.width = 1;
      canvas.height = 1;
      probeContext = canvas.getContext("2d");
    } catch {
      probeContext = null;
    }
  }
  if (!probeContext) return null;
  try {
    probeContext.fillStyle = "#000000";
    probeContext.fillStyle = raw;
    const normalized = probeContext.fillStyle;
    if (normalized.startsWith("#")) return parseHex(normalized);
    if (normalized.startsWith("rgb")) return parseRgbFunc(normalized);
  } catch {
    return null;
  }
  return null;
}

export function parseCssColor(raw: string, alphaMultiplier = 1): RgbaColor {
  const key = raw.trim();
  let base = colorCache.get(key);
  if (!base) {
    const lower = key.toLowerCase();
    base =
      (key.startsWith("#") ? parseHex(key) : null) ??
      (lower.startsWith("rgb") ? parseRgbFunc(key) : null) ??
      SYSTEM_COLOR_FALLBACKS[lower] ??
      resolveViaCanvas(key) ??
      [0.5, 0.55, 0.65, 1];
    if (colorCache.size > 512) {
      colorCache.clear();
    }
    colorCache.set(key, base);
  }
  if (alphaMultiplier === 1) return base;
  return [base[0], base[1], base[2], clamp01(base[3] * alphaMultiplier)];
}
