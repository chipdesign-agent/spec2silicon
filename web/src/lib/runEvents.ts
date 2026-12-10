import type { RunEventV3 } from "../api/enterprise";

export function validateEvent(value: unknown, runId: string): RunEventV3 {
  if (!value || typeof value !== "object") throw new Error("Invalid run event.");
  const v = value as RunEventV3;
  if (v.run_id !== runId || !Number.isSafeInteger(v.seq) || v.seq < 1 || typeof v.kind !== "string" || !v.kind
    || typeof v.created_at !== "string" || !Number.isFinite(Date.parse(v.created_at))
    || !v.payload || typeof v.payload !== "object" || Array.isArray(v.payload)
    || (v.job_id !== null && typeof v.job_id !== "string")) throw new Error("Invalid run event identity or payload.");
  return v;
}

/** 保留命名事件，处理跨 UTF-8 分块及 CRLF；每帧有界，不能把 keepalive 当事件。 */
export async function readEventStream(response: Response, runId: string, signal: AbortSignal, receive: (event: RunEventV3) => void) {
  if (!response.headers.get("content-type")?.includes("text/event-stream") || !response.body) throw new Error("SSE is unavailable; using event polling.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let lines: string[] = [];
  let frameSize = 0;
  const cancel = () => { void reader.cancel().catch(() => undefined); };
  signal.addEventListener("abort", cancel, { once: true });
  function line(value: string) {
    frameSize += value.length;
    if (frameSize > 256 * 1024) throw new Error("SSE frame exceeds the safety limit.");
    if (value !== "") { lines.push(value); return; }
    const data = lines.filter((v) => v.startsWith("data:")).map((v) => v.slice(5).replace(/^ /, "")).join("\n");
    const eventId = lines.find((v) => v.startsWith("id:"))?.slice(3).trim();
    const kind = lines.find((v) => v.startsWith("event:"))?.slice(6).trim();
    lines = []; frameSize = 0;
    if (!data) return;
    const event = validateEvent(JSON.parse(data), runId);
    if ((eventId !== undefined && eventId !== String(event.seq)) || (kind && kind !== event.kind)) throw new Error("SSE envelope does not match the event.");
    receive(event);
  }
  try {
    while (!signal.aborted) {
      const chunk = await reader.read();
      if (chunk.done) break;
      buffer += decoder.decode(chunk.value, { stream: true });
      let end: number;
      while ((end = buffer.indexOf("\n")) >= 0) {
        line(buffer.slice(0, end).replace(/\r$/, "")); buffer = buffer.slice(end + 1);
      }
      if (buffer.length > 256 * 1024) throw new Error("SSE frame exceeds the safety limit.");
    }
    // 未完成帧不提交游标，重连时从最后一个完整事件恢复。
  } finally {
    signal.removeEventListener("abort", cancel);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
