/**
 * 全局错误边界：子树渲染崩溃时显示可读错误页而非白屏。
 *
 * 设计原则：
 * - 只捕获渲染阶段错误（事件处理 / 异步错误不归它管）。
 * - 生产环境隐藏错误堆栈，只给「重新加载」按钮。
 * - 开发环境显示错误消息与堆栈，方便定位。
 * - 提供 onReset 让用户重试，不清空路由状态。
 */
import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
  /** 可选：崩溃时回调（例如上报错误）。 */
  onError?: (error: Error, info: ErrorInfo) => void;
}

interface State {
  error: Error | null;
  hasError: boolean;
}

const DEFAULT_STYLE: React.CSSProperties = {
  margin: "2rem auto",
  maxWidth: "600px",
  padding: "1.5rem",
  border: "1px solid var(--border, #e5e7eb)",
  borderRadius: "8px",
  background: "var(--surface-alt, #f9fafb)",
  fontFamily: "system-ui, sans-serif",
};

const CODE_STYLE: React.CSSProperties = {
  marginTop: "1rem",
  padding: "0.75rem",
  background: "var(--surface, #fff)",
  border: "1px solid var(--border, #e5e7eb)",
  borderRadius: "4px",
  fontSize: "0.8125rem",
  overflow: "auto",
  maxHeight: "200px",
  whiteSpace: "pre-wrap",
  wordBreak: "break-word",
  fontFamily: "ui-monospace, monospace",
};

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { error: null, hasError: false };
  }

  static getDerivedStateFromError(error: Error): State {
    return { error, hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    this.props.onError?.(error, info);
    // 开发环境打印到控制台，方便调试。
    if (import.meta.env.DEV) {
      console.error("[ErrorBoundary] Uncaught rendering error:", error, info);
    }
  }

  reset = (): void => {
    this.setState({ error: null, hasError: false });
  };

  render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div style={DEFAULT_STYLE} role="alert">
          <h2 style={{ margin: "0 0 0.5rem", fontSize: "1.125rem" }}>
            Something went wrong
          </h2>
          <p style={{ margin: "0 0 0.5rem", color: "var(--text-muted, #6b7280)" }}>
            The application encountered an unexpected error. You can try reloading the page.
          </p>
          {import.meta.env.DEV && this.state.error ? (
            <pre style={CODE_STYLE}>
              {this.state.error.message}
              {"\n\n"}
              {this.state.error.stack}
            </pre>
          ) : null}
          <div style={{ marginTop: "1rem", display: "flex", gap: "0.5rem" }}>
            <button
              type="button"
              className="button button-primary"
              onClick={() => window.location.reload()}
            >
              Reload page
            </button>
            <button
              type="button"
              className="button"
              onClick={this.reset}
            >
              Try again
            </button>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}
