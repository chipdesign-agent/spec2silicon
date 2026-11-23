/**
 * 电路图：SVG 走 fetch → Blob URL → <img>，不把 SVG 源码注入 DOM。
 * 服务端已经做过 SVG 安全校验，前端也不使用任何 HTML 注入接口。
 */
import { useEffect, useState } from "react";

import type { ApiClient } from "../api/client";
import { errorMessage } from "../lib/errors";
import type { StageGroup } from "../lib/stages";
import { DownloadButton } from "./DownloadButton";

interface SchematicPanelProps {
  client: ApiClient;
  runId: string;
  group: StageGroup | undefined;
}

export function SchematicPanel({ client, runId, group }: SchematicPanelProps) {
  const eda = group?.final.eda;
  const svg = eda?.kind === "schematic" ? eda.svg : null;
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!svg) {
      return;
    }
    let cancelled = false;
    let objectUrl: string | null = null;
    setLoading(true);
    setError(null);

    client
      .fetchArtifact(runId, svg)
      .then((file) => {
        if (cancelled) {
          return;
        }
        objectUrl = URL.createObjectURL(new Blob([file.blob], { type: "image/svg+xml" }));
        setUrl(objectUrl);
      })
      .catch((cause: unknown) => {
        if (!cancelled) {
          setError(errorMessage(cause));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
      setUrl(null);
    };
  }, [client, runId, svg]);

  if (!group) {
    return <p className="muted">The schematic was not requested for this run.</p>;
  }
  if (!eda || eda.kind !== "schematic") {
    return (
      <p className="muted">
        Schematic stage status {group.final.status}, but no schematic evidence is attached.
      </p>
    );
  }

  return (
    <div>
      <p className="muted">
        cells {eda.cells ?? "n/a"} · connection bits {eda.connection_bits ?? "n/a"} · isolation{" "}
        {eda.isolation}
      </p>
      {loading ? <p className="muted">Rendering schematic…</p> : null}
      {error ? <p className="inline-error">{error}</p> : null}
      {url ? (
        <img className="schematic" src={url} alt="Generated schematic of the synthesized netlist" />
      ) : null}
      <div className="downloads">
        <DownloadButton client={client} runId={runId} artifact={eda.svg} label="SVG" />
        <DownloadButton client={client} runId={runId} artifact={eda.netlist} label="JSON netlist" />
        <DownloadButton client={client} runId={runId} artifact={eda.report} label="report" />
      </div>
    </div>
  );
}
