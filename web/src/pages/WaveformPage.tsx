import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import type { SpaceRefV3 } from "../api/enterprise";
import type { WorkspaceClient } from "../api/workspace";
import { CapabilityNotice } from "../components/CapabilityNotice";
import { VcdWaveform } from "../components/VcdWaveform";
import { WaveformEvidence as ServerWaveformEvidence } from "../components/reports/ServerEvidence";
import { loadManifest, verifyDownload, type ManifestArtifact } from "../lib/reportEvidence";
import { MAX_VCD_BYTES, parseVcd, type VcdTrace } from "../lib/vcd";

interface Props { api: WorkspaceClient; scope: SpaceRefV3; root: string }
export function WaveformPage(props: Props) {
  const { runId = "", stageId = "", artifactName = "" } = useParams();
  const [query] = useSearchParams();
  const raw = query.get("manifest");
  const requestedSignal = query.get("signal");
  const selectedSignal = requestedSignal && requestedSignal.length <= 512 ? requestedSignal : undefined;
  const version = raw && /^[1-9][0-9]*$/.test(raw) && Number.isSafeInteger(Number(raw)) ? Number(raw) : null;
  if (version === null) return <p role="alert">A valid pinned manifest version is required for waveform inspection.</p>;
  return <WaveformEvidence key={`${props.root}:${runId}:${version}:${stageId}:${artifactName}:${selectedSignal ?? ""}`} {...props} id={runId} version={version} stageId={stageId} name={artifactName}
    indexed={query.get("mode") === "index"} selectedSignal={selectedSignal} />;
}

function WaveformEvidence({ api, scope, root, id, version, stageId, name, indexed, selectedSignal }: Props & {
  id: string; version: number; stageId: string; name: string; indexed: boolean; selectedSignal?: string;
}) {
  const [trace, setTrace] = useState<VcdTrace | null>(null);
  const [artifact, setArtifact] = useState<ManifestArtifact | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [canceled, setCanceled] = useState(false);
  const [tick, setTick] = useState(0);
  const request = useRef<AbortController | null>(null);
  const { tenant, project, workspace } = scope;
  useEffect(() => {
    if (indexed) { setLoading(false); return; }
    const controller = new AbortController();
    request.current = controller;
    setTrace(null); setArtifact(null); setError(null); setLoading(true); setCanceled(false);
    async function load() {
      const result = await loadManifest(api, { tenant, project, workspace }, id, version, controller.signal);
      const ref = result.value.stages.find((stage) => stage.stage_id === stageId)?.publication?.simulation?.waveform;
      if (!ref || ref.name !== name || !ref.filename.endsWith(".vcd")) throw new Error("This pinned manifest does not publish the requested VCD waveform.");
      setArtifact(ref);
      if (ref.size_bytes > MAX_VCD_BYTES) throw new Error("Waveform exceeds the 8 MiB local preview limit. Use the server-indexed mode, or download the dump from the report page for local inspection.");
      const file = await api.artifact(id, version, stageId, name, controller.signal, MAX_VCD_BYTES);
      await verifyDownload(file, ref.checksum, ref.attempt.fence, ref.size_bytes, controller.signal);
      const value = parseVcd(await file.blob.text());
      controller.signal.throwIfAborted();
      if (!value.signals.length) throw new Error("The published dump contains no readable signals.");
      setTrace(value);
    }
    void load().catch((cause: unknown) => { if (!controller.signal.aborted) setError(cause); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [api, tenant, project, workspace, id, version, stageId, name, tick, indexed]);
  const params = new URLSearchParams({ manifest: String(version) });
  if (selectedSignal) params.set("signal", selectedSignal);
  const anchor = `${root}/runs/${id}/waveforms/${encodeURIComponent(stageId)}/${encodeURIComponent(name)}?${params}`;
  return <section className="stack waveform-page"><nav className="row wrap" aria-label="Waveform breadcrumb">
    <Link to={`${root}/reports/${id}?manifest=${version}`}>← Pinned report v{version}</Link><Link to={`${root}/runs/${id}`}>Current run</Link>
    <Link to={indexed ? anchor : `${anchor}&mode=index`}>{indexed ? "Switch to local VCD preview" : "Switch to server-indexed browsing"}</Link></nav>
    <h1>Waveform · {stageId}</h1><p>Run {id} · Manifest v{version}</p>
    {indexed
      ? <p className="muted">Server-indexed browsing: the service parses the checksum-verified dump and returns the signal
        table and window change points. No dump bytes are transferred to this page, and the returned points are raw
        transitions rather than a resampled trace.</p>
      : <p className="muted">Small-file VCD preview (up to 8 MiB, 48 signals and 200,000 changes), parsed in this browser
        from checksum-verified bytes. Cursor times come from the raw VCD, not failure cycles.</p>}
    {artifact ? <p>{artifact.filename} · {artifact.size_bytes} bytes · <code>{artifact.checksum}</code></p> : null}
    <CapabilityNotice error={error} capability="Pinned waveform" />
    {indexed ? <ServerWaveformEvidence api={api} id={id} version={version} stageId={stageId} preferredPath={selectedSignal} /> : null}
    {!indexed && loading ? <div className="row"><span role="status">Loading and verifying waveform…</span><button type="button" onClick={() => { request.current?.abort(); setCanceled(true); setLoading(false); }}>Cancel waveform load</button></div> : null}
    {canceled ? <p role="status">Waveform load canceled.</p> : null}
    {!indexed && !loading && !trace ? <button type="button" onClick={() => setTick((v) => v + 1)}>Reload waveform</button> : null}
    {trace && selectedSignal && trace.signals.filter(item => item.name === selectedSignal).length !== 1 ? <p role="status">
      The selected path is unavailable in the local preview. Use the server index for the full signal list.</p> : null}
    {trace ? <VcdWaveform trace={trace} initialSignal={selectedSignal} /> : null}
  </section>;
}
