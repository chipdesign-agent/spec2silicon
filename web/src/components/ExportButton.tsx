/** 导出：调 /export，按响应头 X-Export-Package 标注包类型，再触发下载。 */
import { useState } from "react";

import type { ApiClient, ExportPackageKind } from "../api/client";
import { triggerDownload } from "../lib/download";
import { errorMessage } from "../lib/errors";

const PACKAGE_HINT: Record<Exclude<ExportPackageKind, "unknown">, string> = {
  verified: "Includes a passing simulation evidence trail.",
  diagnostic: "Diagnostic only: this run has no passing simulation evidence.",
};

function kindTone(kind: ExportPackageKind): string {
  if (kind === "verified") {
    return "badge-ok";
  }
  return kind === "diagnostic" ? "badge-warn" : "badge-muted";
}

interface ExportButtonProps {
  client: ApiClient;
  runId: string;
}

export function ExportButton({ client, runId }: ExportButtonProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ kind: ExportPackageKind; filename: string } | null>(null);

  const onClick = async () => {
    setBusy(true);
    setError(null);
    try {
      const exported = await client.exportRun(runId);
      setResult({ kind: exported.packageKind, filename: exported.filename });
      triggerDownload(exported.blob, exported.filename);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="export">
      <div className="row">
        <button type="button" className="button" onClick={onClick} disabled={busy}>
          {busy ? "Packaging…" : "Export run package"}
        </button>
        {result ? (
          <>
            <span className={`badge ${kindTone(result.kind)}`}>package: {result.kind}</span>
            <span className="mono">{result.filename}</span>
          </>
        ) : null}
      </div>
      {result && result.kind !== "unknown" ? (
        <p className="muted">{PACKAGE_HINT[result.kind]}</p>
      ) : null}
      {error ? <p className="inline-error">{error}</p> : null}
    </div>
  );
}
