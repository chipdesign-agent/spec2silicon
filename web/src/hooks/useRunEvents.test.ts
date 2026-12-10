import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { EnterpriseClient, RunEventV3 } from "../api/enterprise";
import { ApiError } from "../api/shared";
import { readEventStream } from "../lib/runEvents";
import { useRunEvents } from "./useRunEvents";

const scope = { tenant: "t", project: "p", workspace: "w" };
const event = (seq: number, run_id = "run", kind = "stage_updated"): RunEventV3 => ({ run_id, seq, kind, job_id: null, created_at: "2026-12-01T00:00:00Z", payload: { text: "仿真" } });
const frame = (v: RunEventV3) => `id: ${v.seq}\r\nevent: ${v.kind}\r\ndata: ${JSON.stringify(v)}\r\n\r\n`;
function stream(text: string, cancel = vi.fn(), close = true) {
  return new Response(new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode(text)); if (close) c.close(); }, cancel }), { headers: { "Content-Type": "text/event-stream" } });
}
const clientOf = (page: unknown, stream: unknown) => ({ runEventsPage: page, streamRunEvents: stream }) as EnterpriseClient;
afterEach(() => vi.useRealTimers());

it("parses named events across UTF-8 and CRLF chunk boundaries, ignoring keepalive", async () => {
  const bytes = new TextEncoder().encode(": ping\r\n\r\n" + frame(event(1)));
  const response = new Response(new ReadableStream({ start(c) { for (const byte of bytes) c.enqueue(new Uint8Array([byte])); c.close(); } }), { headers: { "Content-Type": "text/event-stream" } });
  const receive = vi.fn();
  await readEventStream(response, "run", new AbortController().signal, receive);
  expect(receive).toHaveBeenCalledExactlyOnceWith(event(1));
});
it("rejects wrong-run events, envelope mismatch, oversized frames and non-SSE responses", async () => {
  const receive = vi.fn();
  for (const response of [stream(frame(event(1, "wrong"))), stream(frame(event(1)).replace("id: 1", "id: 2")), stream("data: " + "x".repeat(300000)), new Response("{}")]) {
    await expect(readEventStream(response, "run", new AbortController().signal, receive)).rejects.toThrow();
  }
  expect(receive).not.toHaveBeenCalled();
});
it("does not advance the cursor for an incomplete final frame", async () => {
  const receive = vi.fn();
  await readEventStream(stream(frame(event(1)).trimEnd()), "run", new AbortController().signal, receive);
  expect(receive).not.toHaveBeenCalled();
});
it("deduplicates and orders paged events, without opening an SSE connection for a terminal run", async () => {
  const page = vi.fn().mockResolvedValue({ run_id: "run", items: [event(2), event(1), event(2)], latest_seq: 2 });
  const sse = vi.fn();
  const client = clientOf(page, sse);
  const { result } = renderHook(() => useRunEvents(client, scope, "run", false, vi.fn()));
  await waitFor(() => expect(result.current.status).toBe("Complete"));
  expect(result.current.events.map((v) => v.seq)).toEqual([1, 2]);
  expect(sse).not.toHaveBeenCalled();
});
it("keeps a bounded activity window while catching up multiple event pages", async () => {
  const page = vi.fn().mockImplementation(async (_scope, id, after: number) => ({ run_id: id,
    items: Array.from({ length: Math.min(200, 600 - after) }, (_, i) => event(after + i + 1)), latest_seq: 600 }));
  const client = clientOf(page, vi.fn());
  const { result } = renderHook(() => useRunEvents(client, scope, "run", false, vi.fn()));
  await waitFor(() => expect(result.current.status).toBe("Complete"));
  expect(page).toHaveBeenCalledTimes(3);
  expect(result.current.events).toHaveLength(500);
  expect(result.current.events[0]!.seq).toBe(101);
});
it("resumes from the last complete seq after disconnect, not from zero", async () => {
  vi.useFakeTimers();
  const page = vi.fn().mockImplementation(async (_scope, _id, seq: number) => ({ run_id: "run", items: seq === 0 ? [event(1)] : [], latest_seq: Math.max(1, seq) }));
  const sse = vi.fn().mockImplementationOnce(async () => stream(frame(event(2))))
    .mockImplementation(async () => stream("", vi.fn(), false));
  const refresh = vi.fn();
  const client = clientOf(page, sse);
  const { result, unmount } = renderHook(() => useRunEvents(client, scope, "run", true, refresh));
  await act(async () => { await vi.advanceTimersByTimeAsync(3100); });
  expect(sse.mock.calls[0]![2]).toBe(1);
  expect(sse.mock.calls[1]![2]).toBe(2);
  expect(page.mock.calls[1]![2]).toBe(2);
  expect(result.current.events.map((v) => v.seq)).toEqual([1, 2]);
  expect(refresh).toHaveBeenCalled();
  unmount();
});
it("recovers a stream sequence gap through ordered pages and requests an authoritative snapshot", async () => {
  vi.useFakeTimers();
  const page = vi.fn().mockResolvedValueOnce({ run_id: "run", items: [event(1)], latest_seq: 1 })
    .mockResolvedValue({ run_id: "run", items: [event(3), event(2)], latest_seq: 3 });
  const sse = vi.fn().mockImplementationOnce(async () => stream(frame(event(3))))
    .mockImplementation(async () => stream("", vi.fn(), false));
  const refresh = vi.fn();
  const client = clientOf(page, sse);
  const { result, unmount } = renderHook(() => useRunEvents(client, scope, "run", true, refresh));
  await act(async () => { await vi.advanceTimersByTimeAsync(3500); });
  expect(result.current.events.map((v) => v.seq)).toEqual([1, 2, 3]);
  expect(result.current.gap).toBe(true);
  expect(refresh).toHaveBeenCalled();
  unmount();
});
it.each([401, 403, 404])("stops timers, clears activity and refreshes authoritative state on %s", async (status) => {
  vi.useFakeTimers();
  const page = vi.fn().mockResolvedValue({ run_id: "run", items: [event(1)], latest_seq: 1 });
  const sse = vi.fn().mockRejectedValue(new ApiError(status, "DENIED", "denied", null));
  const refresh = vi.fn();
  const client = clientOf(page, sse);
  const { result, unmount } = renderHook(() => useRunEvents(client, scope, "run", true, refresh));
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(result.current.status).toBe("Unavailable");
  expect(result.current.events).toEqual([]);
  expect(refresh).toHaveBeenCalledOnce();
  await act(async () => { await vi.advanceTimersByTimeAsync(30400); });
  expect(page).toHaveBeenCalledOnce();
  expect(sse).toHaveBeenCalledOnce();
  expect(refresh).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
  unmount();
});

it("reconciles one idle stream every ten seconds, skips hidden tabs and stops on pause or unmount", async () => {
  vi.useFakeTimers();
  const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(false);
  const page = vi.fn().mockResolvedValue({ run_id: "run", items: [], latest_seq: 0 });
  const cancel = vi.fn();
  const sse = vi.fn().mockImplementation(async () => stream("", cancel, false));
  const refresh = vi.fn();
  const client = clientOf(page, sse);
  const { result, unmount } = renderHook(() => useRunEvents(client, scope, "run", true, refresh));
  await act(async () => { await vi.advanceTimersByTimeAsync(10399); });
  expect(result.current.status).toBe("Live");
  expect(refresh).not.toHaveBeenCalled();
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(refresh).toHaveBeenCalledOnce();
  expect(sse).toHaveBeenCalledOnce();
  hidden.mockReturnValue(true);
  await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
  expect(refresh).toHaveBeenCalledOnce();
  hidden.mockReturnValue(false);
  await act(async () => { result.current.setPaused(true); });
  expect(result.current.status).toBe("Paused");
  expect(cancel).toHaveBeenCalledOnce();
  await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
  expect(refresh).toHaveBeenCalledOnce();
  await act(async () => { result.current.setPaused(false); });
  await act(async () => { await vi.advanceTimersByTimeAsync(10400); });
  expect(refresh).toHaveBeenCalledTimes(2);
  expect(sse).toHaveBeenCalledTimes(2);
  unmount();
  await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
  expect(refresh).toHaveBeenCalledTimes(2);
  expect(cancel).toHaveBeenCalledTimes(2);
  expect(vi.getTimerCount()).toBe(0);
  hidden.mockRestore();
});
it("does not treat a finished job as a finished multi-stage run, and aborts on route change", async () => {
  const cancel = vi.fn();
  const page = vi.fn().mockImplementation(async (_scope, id) => ({ run_id: id, items: [], latest_seq: 0 }));
  const sse = vi.fn().mockImplementation(async (_scope, id) => stream(frame(event(1, id, "job_finished")), cancel, false));
  const client = clientOf(page, sse);
  const { result, rerender, unmount } = renderHook(({ id }) => useRunEvents(client, scope, id, true, vi.fn()), { initialProps: { id: "run" } });
  await waitFor(() => expect(result.current.events).toHaveLength(1));
  expect(result.current.status).toBe("Live");
  rerender({ id: "next" });
  await waitFor(() => expect(result.current.events[0]?.run_id).toBe("next"));
  expect(cancel).toHaveBeenCalledOnce();
  expect((sse.mock.calls[0]![3] as AbortSignal).aborted).toBe(true);
  unmount();
  await waitFor(() => expect(cancel).toHaveBeenCalledTimes(2));
});
