/**
 * SSE 帧解析（C 批）。
 *
 * 只处理 `id` / `event` / `data` 与注释帧（keepalive）；`retry` 由调用方自己的
 * 退避策略决定，不交给浏览器默认值。多行 `data` 按规范用换行拼接。
 */
export interface SseFrame {
  /** 服务端 run 内单调 seq；非法 id 一律为 null。 */
  id: number | null;
  event: string | null;
  data: string;
}

function parseFrame(raw: string): SseFrame | null {
  if (!raw || raw.startsWith(":")) {
    return null;
  }
  let id: number | null = null;
  let event: string | null = null;
  const data: string[] = [];
  for (const line of raw.split("\n")) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    const sep = line.indexOf(":");
    const field = sep === -1 ? line : line.slice(0, sep);
    const value = sep === -1 ? "" : line.slice(sep + 1).replace(/^ /, "");
    if (field === "id") {
      const parsed = Number(value);
      id = Number.isInteger(parsed) && parsed > 0 ? parsed : null;
    } else if (field === "event") {
      event = value || null;
    } else if (field === "data") {
      data.push(value);
    }
  }
  if (data.length === 0) {
    return null;
  }
  return { id, event, data: data.join("\n") };
}

export class SseParser {
  private buffer = "";

  /** 喂入任意切分的文本块，返回本次完整帧。 */
  push(chunk: string): SseFrame[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const frames: SseFrame[] = [];
    let index = this.buffer.indexOf("\n\n");
    while (index >= 0) {
      const raw = this.buffer.slice(0, index);
      this.buffer = this.buffer.slice(index + 2);
      const frame = parseFrame(raw);
      if (frame) {
        frames.push(frame);
      }
      index = this.buffer.indexOf("\n\n");
    }
    return frames;
  }
}
