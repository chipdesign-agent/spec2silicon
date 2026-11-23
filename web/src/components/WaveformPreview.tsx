/**
 * 波形预览：拉取单个 VCD → 体积检查 → 解析 → 渲染。
 * 超过 MAX_VCD_BYTES 时只提示下载，不做静默截断（截断的 VCD 画出来是错的）。
 *
 * 本组件不启动任何程序，也不探测“用户电脑上有没有装查看器”：浏览器没有枚举
 * 本机已安装程序的 API。对外只有「Download dump」——把字节交给用户自己的电脑，
 * 由用户在本机查看器里打开。服务端曾提供“代为打开 GTKWave”的端点，但它只对
 * 服务端那台机器的图形会话有意义，对网页用户不可用，已整体删除（见 PROGRESS）。
 *
 * `linking` 是可选的信号联动句柄：由页面持有（写 URL），这里只透传，
 * 不自己存选中状态，避免两个页签各自维护一份互相不知道的选择。
 */
import { useEffect, useState, type ReactNode } from "react";

import type { ApiClient, ArtifactHandle } from "../api/client";
import { triggerDownload } from "../lib/download";
import { errorMessage } from "../lib/errors";
import { formatBytes } from "../lib/format";
import type { SignalLinking } from "../lib/signalLines";
import { MAX_VCD_BYTES, parseVcd, type VcdTrace } from "../lib/vcd";
import { VcdWaveform } from "./VcdWaveform";

type PreviewState =
  | { phase: "loading" }
  | { phase: "ready"; trace: VcdTrace }
  | { phase: "too-large"; size: number }
  | { phase: "error"; message: string };

/** 下载到用户本机：浏览器看不到本机装了什么，所以只有成功/失败两态。 */
type DownloadState = { phase: "idle" } | { phase: "saving" } | { phase: "failed"; message: string };

export function WaveformPreview({
  client,
  runId,
  artifact,
  linking,
}: {
  client: ApiClient;
  runId: string;
  artifact: ArtifactHandle;
  linking?: SignalLinking;
}) {
  const [state, setState] = useState<PreviewState>({ phase: "loading" });
  const [downloadState, setDownloadState] = useState<DownloadState>({ phase: "idle" });

  useEffect(() => {
    let cancelled = false;
    setState({ phase: "loading" });

    client
      .fetchArtifact(runId, artifact)
      .then(async (file) => {
        if (cancelled) {
          return;
        }
        if (file.blob.size > MAX_VCD_BYTES) {
          setState({ phase: "too-large", size: file.blob.size });
          return;
        }
        const text = await file.blob.text();
        if (cancelled) {
          return;
        }
        setState({ phase: "ready", trace: parseVcd(text) });
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setState({ phase: "error", message: errorMessage(cause) });
        }
      });

    return () => {
      cancelled = true;
    };
  }, [client, runId, artifact]);

  const handleDownload = async () => {
    setDownloadState({ phase: "saving" });
    try {
      const file = await client.fetchArtifact(runId, artifact);
      triggerDownload(file.blob, file.filename ?? artifact.filename);
      setDownloadState({ phase: "idle" });
    } catch (cause: unknown) {
      setDownloadState({ phase: "failed", message: errorMessage(cause) });
    }
  };

  let body: ReactNode;
  if (state.phase === "loading") {
    body = <p className="muted">Loading waveform…</p>;
  } else if (state.phase === "error") {
    body = <p className="inline-error">{state.message}</p>;
  } else if (state.phase === "too-large") {
    body = (
      <p className="badge badge-warn">
        Waveform is {formatBytes(state.size)}, above the {formatBytes(MAX_VCD_BYTES)} in-browser
        limit. Download it and open it in GTKWave or another VCD viewer on your computer.
      </p>
    );
  } else if (state.trace.signals.length === 0) {
    body = (
      <p className="muted">
        No signals were declared in this dump, or the header could not be parsed.
      </p>
    );
  } else {
    body = <VcdWaveform trace={state.trace} linking={linking} />;
  }

  return (
    <div className="waveform-preview">
      <div className="row toolbar waveform-viewer-bar">
        <button
          type="button"
          onClick={handleDownload}
          disabled={downloadState.phase === "saving"}
          title="Download the dump and open it with a viewer on your own computer"
        >
          {downloadState.phase === "saving" ? "Preparing…" : "Download dump"}
        </button>
        <span className="muted">
          The page cannot launch programs on your computer; open the downloaded dump with your own
          VCD viewer.
        </span>
        {downloadState.phase === "failed" ? (
          <span className="inline-error">{downloadState.message}</span>
        ) : null}
      </div>
      {body}
    </div>
  );
}
