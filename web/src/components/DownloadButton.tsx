/** 产物下载：接口需要 Bearer，必须 fetch 成 Blob 再触发下载。 */
import { useState } from "react";

import type { ApiClient, ArtifactHandle } from "../api/client";
import { triggerDownload } from "../lib/download";
import { errorMessage } from "../lib/errors";

interface DownloadButtonProps {
  client: ApiClient;
  runId: string;
  artifact: ArtifactHandle;
  label?: string;
}

export function DownloadButton({ client, runId, artifact, label }: DownloadButtonProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const onClick = async () => {
    setBusy(true);
    setError(null);
    try {
      const file = await client.fetchArtifact(runId, artifact);
      triggerDownload(file.blob, file.filename);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="download">
      <button type="button" className="link-button" onClick={onClick} disabled={busy}>
        {busy ? "Fetching…" : (label ?? `Download ${artifact.filename}`)}
      </button>
      {error ? <span className="inline-error">{error}</span> : null}
    </span>
  );
}
