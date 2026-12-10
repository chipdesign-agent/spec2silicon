/**
 * Monaco 并排 Diff：只读展示两份文本的差异，复用 RTL 编辑器的本地 Monaco 装配。
 *
 * 与 `CodeEditor` 相同的三个取舍：
 *
 * * 只在浏览器实例化，jsdom 没有布局与 ResizeObserver；加载失败通过 `onError`
 *   上报，由调用方退回服务端 hunks，不留空白面板。
 * * `ignoreTrimWhitespace: false`：行尾空格与缩进变化在 RTL 里是有意义的改动，
 *   Monaco 默认会忽略它们，这里不能沿用默认值。
 * * 两个 model 必须自己销毁：DiffEditor 不会替调用方释放 `createModel` 的产物，
 *   反复切换文件会一直堆在 Monaco 的 model 注册表里。
 */
import { useEffect, useRef, useState } from "react";
import type * as Monaco from "monaco-editor";

import { loadMonaco, type MonacoApi } from "../lib/monacoEnv";
import { SV_LANGUAGE_ID, SV_THEME_DARK, SV_THEME_LIGHT } from "../lib/svLanguage";

function themeName(): string {
  return prefersDark() ? SV_THEME_DARK : SV_THEME_LIGHT;
}

export interface CodeDiffProps {
  original: string;
  modified: string;
  /** 建实例或加载失败时上报，由上层退回纯文本。 */
  onError: (message: string) => void;
}

function prefersDark(): boolean {
  const explicit = document.documentElement.dataset.theme;
  if (explicit === "dark" || explicit === "light") return explicit === "dark";
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export default function CodeDiff({ original, modified, onError }: CodeDiffProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const editorRef = useRef<Monaco.editor.IStandaloneDiffEditor | null>(null);
  const modelsRef = useRef<{ original: Monaco.editor.ITextModel; modified: Monaco.editor.ITextModel } | null>(null);
  const monacoRef = useRef<MonacoApi | null>(null);
  const errorRef = useRef(onError);
  const sidesRef = useRef({ original, modified });
  const [ready, setReady] = useState(false);

  // 回调与正文存 ref：实例只建一次，不能因为父组件重渲染换了函数就重建。
  errorRef.current = onError;
  sidesRef.current = { original, modified };

  useEffect(() => {
    let disposed = false;
    loadMonaco()
      .then((monaco) => {
        const host = hostRef.current;
        if (disposed || !host) {
          return;
        }
        monacoRef.current = monaco;
        const editor = monaco.editor.createDiffEditor(host, {
          readOnly: true,
          renderSideBySide: true,
          enableSplitViewResizing: false,
          ignoreTrimWhitespace: false,
          renderIndicators: true,
          renderOverviewRuler: false,
          automaticLayout: true,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          lineNumbersMinChars: 4,
          fontSize: 12,
          fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
          padding: { top: 8, bottom: 8 },
        });
        const models = {
          original: monaco.editor.createModel(sidesRef.current.original, SV_LANGUAGE_ID),
          modified: monaco.editor.createModel(sidesRef.current.modified, SV_LANGUAGE_ID),
        };
        editor.setModel(models);
        editorRef.current = editor;
        modelsRef.current = models;
        monaco.editor.setTheme(themeName());
        setReady(true);
      })
      .catch((cause: unknown) => {
        if (!disposed) {
          errorRef.current(cause instanceof Error ? cause.message : String(cause));
        }
      });

    return () => {
      disposed = true;
      editorRef.current?.dispose();
      editorRef.current = null;
      modelsRef.current?.original.dispose();
      modelsRef.current?.modified.dispose();
      modelsRef.current = null;
      monacoRef.current = null;
    };
    // 只建一次：正文与主题在下面的 effect 里增量同步。
  }, []);

  // 换文件或换 revision 时整篇替换；只在内容真的不同时写，避免清掉滚动位置。
  useEffect(() => {
    if (!ready) return;
    const model = modelsRef.current?.original;
    if (model && model.getValue() !== original) model.setValue(original);
  }, [ready, original]);

  useEffect(() => {
    if (!ready) return;
    const model = modelsRef.current?.modified;
    if (model && model.getValue() !== modified) model.setValue(modified);
  }, [ready, modified]);

  // 与画布共用根节点主题；Monaco 自己不会监听属性或 media query。
  useEffect(() => {
    if (!ready) return;
    const monaco = monacoRef.current;
    if (!monaco) return;
    const query = typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    const apply = () => monaco.editor.setTheme(themeName());
    const observer = new MutationObserver(apply);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class", "style"] });
    apply();
    query?.addEventListener("change", apply);
    return () => { observer.disconnect(); query?.removeEventListener("change", apply); };
  }, [ready]);

  return <div className="code-diff" ref={hostRef} role="group" aria-label="Revision file side-by-side diff" />;
}
