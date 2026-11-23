/** 产物表：按 kind 筛选；文本预览限 256 KiB，SVG 走图片分支，下载一律 fetch → blob。 */
import { useEffect, useMemo, useState } from "react";

import type { ApiClient } from "../api/client";
import type { ArtifactKind, ArtifactView } from "../api/types";
import { errorMessage } from "../lib/errors";
import { formatBytes, shortChecksum } from "../lib/format";
import { DownloadButton } from "./DownloadButton";
import { WaveformPreview } from "./WaveformPreview";

/** 文本预览上限：超过就只读这么多并显式标注"已截断"。 */
export const PREVIEW_LIMIT_BYTES = 256 * 1024;

const TEXT_EXTENSIONS: readonly string[] = [
  "sv",
  "v",
  "vh",
  "txt",
  "log",
  "json",
  "yaml",
  "yml",
  "xml",
  "sdc",
  "sby",
  "csv",
];

function extensionOf(filename: string): string {
  const dot = filename.lastIndexOf(".");
  return dot === -1 ? "" : filename.slice(dot + 1).toLowerCase();
}

export function isTextPreviewable(filename: string): boolean {
  return TEXT_EXTENSIONS.includes(extensionOf(filename));
}

export function isImagePreviewable(filename: string, mediaType: string): boolean {
  return extensionOf(filename) === "svg" || mediaType.toLowerCase().includes("svg");
}

/** VCD 走专用波形视图，不进文本预览（文本分支无法画图，且体积常超文本上限）。 */
export function isWaveformPreviewable(filename: string): boolean {
  return extensionOf(filename) === "vcd";
}

type PreviewState =
  | { phase: "loading" }
  | { phase: "text"; text: string; truncated: boolean }
  | { phase: "image"; url: string }
  | { phase: "error"; message: string };

/** 单条预览：按扩展名决定读成文本还是图片，卸载时回收 blob URL。 */
function ArtifactPreview({
  client,
  runId,
  artifact,
}: {
  client: ApiClient;
  runId: string;
  artifact: ArtifactView;
}) {
  const [state, setState] = useState<PreviewState>({ phase: "loading" });
  const image = isImagePreviewable(artifact.filename, artifact.media_type);

  useEffect(() => {
    let cancelled = false;
    let objectUrl: string | null = null;
    setState({ phase: "loading" });

    client
      .fetchArtifact(runId, artifact)
      .then(async (file) => {
        if (cancelled) {
          return;
        }
        if (image) {
          objectUrl = URL.createObjectURL(new Blob([file.blob], { type: "image/svg+xml" }));
          setState({ phase: "image", url: objectUrl });
          return;
        }
        const truncated = file.blob.size > PREVIEW_LIMIT_BYTES;
        const slice = truncated ? file.blob.slice(0, PREVIEW_LIMIT_BYTES) : file.blob;
        setState({ phase: "text", text: await slice.text(), truncated });
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setState({ phase: "error", message: errorMessage(cause) });
        }
      });

    return () => {
      cancelled = true;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [client, runId, artifact, image]);

  if (state.phase === "loading") {
    return <p className="muted">Loading preview…</p>;
  }
  if (state.phase === "error") {
    return <p className="inline-error">{state.message}</p>;
  }
  if (state.phase === "image") {
    return (
      <figure className="preview">
        <img
          className="schematic"
          src={state.url}
          alt={`Rendered preview of ${artifact.filename}`}
        />
        <figcaption className="muted">{artifact.filename}</figcaption>
      </figure>
    );
  }
  return (
    <div className="preview">
      {state.truncated ? (
        <p className="badge badge-warn">
          Preview truncated at {formatBytes(PREVIEW_LIMIT_BYTES)} of{" "}
          {formatBytes(artifact.size_bytes)}
        </p>
      ) : null}
      <pre className="code-block">{state.text}</pre>
    </div>
  );
}

interface ArtifactTableProps {
  client: ApiClient;
  runId: string;
  artifacts: ArtifactView[];
}

export function ArtifactTable({ client, runId, artifacts }: ArtifactTableProps) {
  const [kind, setKind] = useState<ArtifactKind | "ALL">("ALL");
  const [previewKey, setPreviewKey] = useState<string | null>(null);

  const kinds = useMemo(() => {
    const seen = new Set<ArtifactKind>();
    for (const artifact of artifacts) {
      seen.add(artifact.kind);
    }
    return [...seen].sort();
  }, [artifacts]);

  const visible = kind === "ALL" ? artifacts : artifacts.filter((item) => item.kind === kind);

  if (artifacts.length === 0) {
    return <p className="muted">No artifacts have been recorded for this run.</p>;
  }

  return (
    <div>
      <div className="row toolbar">
        <label>
          Kind{" "}
          <select
            value={kind}
            onChange={(event) => setKind(event.target.value as ArtifactKind | "ALL")}
          >
            <option value="ALL">All ({artifacts.length})</option>
            {kinds.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        </label>
        <span className="muted">
          {visible.length} of {artifacts.length} artifacts
        </span>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Version</th>
            <th>Kind</th>
            <th>Filename</th>
            <th>Size</th>
            <th>Media type</th>
            <th>Checksum</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {visible.map((artifact) => {
            const key = `${artifact.name}@${artifact.version}`;
            const previewable =
              isWaveformPreviewable(artifact.filename) ||
              isTextPreviewable(artifact.filename) ||
              isImagePreviewable(artifact.filename, artifact.media_type);
            return (
              <tr key={key}>
                <td className="mono">{artifact.name}</td>
                <td>{artifact.version}</td>
                <td>{artifact.kind}</td>
                <td className="mono">{artifact.filename}</td>
                <td>{formatBytes(artifact.size_bytes)}</td>
                <td className="muted">{artifact.media_type}</td>
                <td className="mono" title={artifact.checksum}>
                  {shortChecksum(artifact.checksum)}
                </td>
                <td className="downloads">
                  {previewable ? (
                    <button
                      type="button"
                      className="link-button"
                      aria-expanded={previewKey === key}
                      onClick={() => setPreviewKey(previewKey === key ? null : key)}
                    >
                      {previewKey === key ? "Hide" : "Preview"}
                    </button>
                  ) : (
                    <span className="muted">no preview</span>
                  )}
                  <DownloadButton client={client} runId={runId} artifact={artifact} label="Download" />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {previewKey
        ? (() => {
            const active = visible.find((item) => `${item.name}@${item.version}` === previewKey);
            if (!active) {
              return null;
            }
            return (
              <section className="preview-panel">
                <header className="row">
                  <strong className="mono">{active.filename}</strong>
                  <span className="muted">
                    v{active.version} · {active.kind}
                  </span>
                </header>
                {isWaveformPreviewable(active.filename) ? (
                  <WaveformPreview client={client} runId={runId} artifact={active} />
                ) : (
                  <ArtifactPreview client={client} runId={runId} artifact={active} />
                )}
              </section>
            );
          })()
        : null}
    </div>
  );
}
