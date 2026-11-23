/** 错误与历史：errors 的 code/message/context 原样展示，history 等宽输出。 */
import type { ApiErrorBody } from "../api/types";

function ValidationList({ body }: { body: ApiErrorBody }) {
  const items = body.context?.errors;
  if (!items || items.length === 0) {
    return null;
  }
  return (
    <ul className="validation-list">
      {items.map((item, index) => (
        <li key={`${item.loc.join(".")}-${index}`}>
          <span className="mono">{item.loc.join(".") || "(body)"}</span>: {item.msg}
        </li>
      ))}
    </ul>
  );
}

interface ErrorsPanelProps {
  errors: ApiErrorBody[];
  history: string[];
}

export function ErrorsPanel({ errors, history }: ErrorsPanelProps) {
  return (
    <div>
      {errors.length === 0 ? (
        <p className="muted">No errors recorded for this run.</p>
      ) : (
        <ul className="error-list">
          {errors.map((error, index) => (
            <li key={`${error.code}-${index}`}>
              <span className="badge badge-bad">{error.code}</span> <span>{error.message}</span>
              <ValidationList body={error} />
            </li>
          ))}
        </ul>
      )}
      {history.length > 0 ? (
        <details className="history">
          <summary>Run history ({history.length} lines)</summary>
          <pre className="code-block">{history.join("\n")}</pre>
        </details>
      ) : null}
    </div>
  );
}
