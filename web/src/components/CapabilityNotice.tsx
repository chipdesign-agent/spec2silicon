import { ApiError } from "../api/shared";

export function CapabilityNotice({ error, onRetry, capability = "This capability" }: {
  error: unknown;
  onRetry?: () => void;
  capability?: string;
}) {
  if (!error) return null;
  if (error instanceof ApiError && (error.status === 404 || error.status === 503)) {
    return <div className="panel stack capability-notice" role="alert">
      <h2>{capability} is not enabled</h2>
      <p>The current workspace or deployment does not expose this v3 capability. No legacy fallback was used.</p>
      <p className="inline-error">{error.code || "CAPABILITY_UNAVAILABLE"} ({error.status})</p>
      {onRetry ? <button type="button" className="button align-start" onClick={onRetry}>Retry</button> : null}
    </div>;
  }
  if (error instanceof ApiError && error.status === 403) {
    return <p role="alert" className="inline-error">You do not have permission to read this resource.</p>;
  }
  const message = error instanceof ApiError ? `${error.code || "REQUEST_FAILED"} (${error.status})`
    : error instanceof Error ? error.message : "Request failed.";
  return <p role="alert" className="inline-error">{message}</p>;
}
