import { Component, type ErrorInfo, type ReactNode } from "react";
import "./ErrorBoundary.css";

interface Props {
  children: ReactNode;
  onError?: (error: Error, info: ErrorInfo) => void;
  recoveryHref?: string;
  onDismiss?: () => void;
}

interface State {
  error: Error | null;
}

/** Keep failures local to the wrapped view. The shell can remain navigable. */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    this.props.onError?.(error, info);
    if (import.meta.env.DEV) console.error("[ErrorBoundary]", error, info);
  }

  reset = (): void => {
    this.setState({ error: null });
  };

  render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <section className="view-recovery" aria-label="Page recovery"
        onKeyDown={(event) => {
          if (event.key === "Escape" && this.props.onDismiss) this.props.onDismiss();
        }}>
        <div className="view-recovery-header">
          <span className="view-recovery-icon" aria-hidden="true">!</span>
          <strong>View unavailable</strong>
          {this.props.onDismiss ? <button type="button" className="view-recovery-close"
            aria-label="Close and return to workspace" onClick={this.props.onDismiss}>×</button> : null}
        </div>
        <p role="alert">This view could not be displayed. Your saved design data has not been changed.</p>
        <details>
          <summary>Diagnostic details</summary>
          <p>Rendering error · {error.name}</p>
          {import.meta.env.DEV ? <pre>{error.message}</pre> : null}
        </details>
        <div className="view-recovery-actions">
          <button type="button" className="button button-primary" onClick={this.reset}>Retry view</button>
          {this.props.onDismiss
            ? <button type="button" className="button" onClick={this.props.onDismiss}>Return to workspace</button>
            : <a className="button" href={this.props.recoveryHref ?? "/projects"}>Go to projects</a>}
        </div>
      </section>
    );
  }
}
