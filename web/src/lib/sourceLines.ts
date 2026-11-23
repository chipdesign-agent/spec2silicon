/**
 * 源码行处理：只做分行、行号定位与夹紧，不做语法解析。
 *
 * 行号是"文件里的第几行"这一客观事实，不携带任何"这行是 Bug"的含义；
 * 调用方不得用它推断失败位置。
 */
export interface SourceLine {
  /** 1-based 行号。 */
  number: number;
  text: string;
}

/** RTL 单文件读取上限；超过就截断并显式标注，避免把大日志读进内存。 */
export const MAX_SOURCE_BYTES = 512 * 1024;

/** 统一换行后按行切分；末尾单个换行不产生额外空行。 */
export function splitLines(text: string): string[] {
  const normalized = text.replace(/\r\n?/g, "\n");
  if (normalized === "") {
    return [];
  }
  const lines = normalized.split("\n");
  if (lines[lines.length - 1] === "") {
    lines.pop();
  }
  return lines;
}

export function numberedLines(text: string): SourceLine[] {
  return splitLines(text).map((line, index) => ({ number: index + 1, text: line }));
}

/**
 * 解析 ``?line=``：只接受正整数，越界夹紧到 ``[1, total]``，非法返回 null。
 * total 为 0（空文件）时一律返回 null，避免给出不存在的行。
 */
export function parseLineParam(raw: string | null, total: number): number | null {
  if (raw === null || total < 1 || !/^\d+$/.test(raw.trim())) {
    return null;
  }
  const value = Number.parseInt(raw.trim(), 10);
  if (!Number.isFinite(value) || value < 1) {
    return null;
  }
  return Math.min(value, total);
}

/** 行号是否落在可显示范围内。 */
export function isLineVisible(line: number, total: number): boolean {
  return total > 0 && line >= 1 && line <= total;
}
