/**
 * Monaco 只读编辑器：SystemVerilog 高亮 + 行锚点 + 点行号回写 URL。
 *
 * 三个刻意的取舍：
 *
 * * 只在浏览器实例化。jsdom 没有布局与 ResizeObserver，`RtlViewer` 在测试模式下
 *   直接走纯文本回退；加载失败时也通过 `onError` 退回去，不留空白面板。
 * * 只有点「行号栏」才回写 `?line=`，点正文不回写：这个参数表达的是行锚点，
 *   如果每次点击都改 URL，浏览器前进/后退会变成噪音。
 * * `automaticLayout` 用 Monaco 自带的 ResizeObserver，面板被折叠/展开时不需要
 *   上层再传宽高。
 */
import { useEffect, useRef, useState } from "react";
import type * as Monaco from "monaco-editor";

import { loadMonaco, type MonacoApi } from "../lib/monacoEnv";
import type { SignalOccurrence } from "../lib/signalLines";
import { registerSystemVerilog, SV_LANGUAGE_ID, SV_THEME_DARK, SV_THEME_LIGHT } from "../lib/svLanguage";

export interface CodeEditorProps {
  text: string;
  readOnly?: boolean;
  onChange?: (text: string) => void;
  /** 需要强调并滚到视口中间的行；null 表示不定位。 */
  targetLine: number | null;
  targetColumn?: number;
  /** 额外的标记行（信号文本匹配结果），只做浅色整行底。 */
  markLines: readonly number[];
  /** 需要逐处高亮的标识符位置（整词，已排除注释与字符串）。 */
  occurrences: readonly SignalOccurrence[];
  onSelectLine: (line: number) => void;
  /** 加载或建实例失败时上报，由上层退回纯文本。 */
  onError: (message: string) => void;
}

function prefersDark(): boolean {
  const explicit = document.documentElement.dataset.theme;
  if (explicit === "dark" || explicit === "light") return explicit === "dark";
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function themeName(): string {
  return prefersDark() ? SV_THEME_DARK : SV_THEME_LIGHT;
}

export default function CodeEditor({
  text,
  readOnly = true,
  onChange,
  targetLine,
  targetColumn,
  markLines,
  occurrences,
  onSelectLine,
  onError,
}: CodeEditorProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const editorRef = useRef<Monaco.editor.IStandaloneCodeEditor | null>(null);
  const monacoRef = useRef<MonacoApi | null>(null);
  const decorationsRef = useRef<Monaco.editor.IEditorDecorationsCollection | null>(null);
  const selectRef = useRef(onSelectLine);
  const errorRef = useRef(onError);
  const changeRef = useRef(onChange);
  const textRef = useRef(text);
  const readOnlyRef = useRef(readOnly);
  const syncingRef = useRef(false);
  const [ready, setReady] = useState(false);

  // 回调存 ref：编辑器的创建只发生一次，不能因为父组件每次渲染换了函数就重建实例。
  selectRef.current = onSelectLine;
  errorRef.current = onError;
  changeRef.current = onChange;
  textRef.current = text;
  readOnlyRef.current = readOnly;

  useEffect(() => {
    let disposed = false;
    loadMonaco()
      .then((monaco) => {
        const host = hostRef.current;
        if (disposed || !host) {
          return;
        }
        monacoRef.current = monaco;
        const editor = monaco.editor.create(host, {
          value: textRef.current,
          language: SV_LANGUAGE_ID,
          theme: themeName(),
          readOnly: readOnlyRef.current,
          domReadOnly: readOnlyRef.current,
          automaticLayout: true,
          minimap: { enabled: false },
          scrollBeyondLastLine: false,
          renderLineHighlight: "line",
          contextmenu: false,
          wordWrap: "off",
          lineNumbersMinChars: 4,
          fontSize: 12,
          fontFamily: "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace",
          padding: { top: 8, bottom: 8 },
        });
        editorRef.current = editor;
        decorationsRef.current = editor.createDecorationsCollection([]);

        const pointer = editor.onMouseDown((event) => {
          if (event.target.type !== monaco.editor.MouseTargetType.GUTTER_LINE_NUMBERS) {
            return;
          }
          const position = event.target.position;
          if (position) {
            selectRef.current(position.lineNumber);
          }
        });
        const changes = editor.onDidChangeModelContent(() => {
          if (!syncingRef.current && !readOnlyRef.current) changeRef.current?.(editor.getValue());
        });
        editor.onDidDispose(() => { pointer.dispose(); changes.dispose(); });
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
      decorationsRef.current = null;
      monacoRef.current = null;
    };
    // 只建一次：text/高亮/主题都在下面的 effect 里增量同步。
  }, []);

  // 换工件时整篇替换；只在内容真的不同时写，避免清掉用户的滚动位置。
  useEffect(() => {
    if (!ready) {
      return;
    }
    const model = editorRef.current?.getModel();
    if (model && model.getValue() !== text) {
      syncingRef.current = true;
      try { model.setValue(text); } finally { syncingRef.current = false; }
      editorRef.current?.setScrollTop(0);
    }
  }, [ready, text]);

  useEffect(() => {
    editorRef.current?.updateOptions({ readOnly, domReadOnly: readOnly });
  }, [ready, readOnly]);

  // 与画布共用根节点主题；Monaco 自己不会监听属性或 media query。
  useEffect(() => {
    if (!ready) {
      return;
    }
    const monaco = monacoRef.current;
    if (!monaco) return;
    const query = typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    const apply = () => {
      registerSystemVerilog(monaco);
      monaco.editor.setTheme(themeName());
    };
    const observer = new MutationObserver(apply);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class", "style"] });
    apply();
    query?.addEventListener("change", apply);
    return () => { observer.disconnect(); query?.removeEventListener("change", apply); };
  }, [ready]);

  // 行装饰：markLines 是弱标记，occurrences 做逐处整词高亮，targetLine 是强标记并负责滚动定位。
  useEffect(() => {
    if (!ready) {
      return;
    }
    const monaco = monacoRef.current;
    const editor = editorRef.current;
    const collection = decorationsRef.current;
    // 重新渲染时若 text 刚换过，用新模型的行数夹紧，防止越界。
    const model = editor?.getModel();
    const total = model?.getLineCount() ?? 0;
    if (!monaco || !editor || !collection || !model || total === 0) {
      return;
    }
    const clamp = (line: number) => Math.min(Math.max(1, line), total);

    const decorations: Monaco.editor.IModelDeltaDecoration[] = markLines.map((line) => ({
      range: new monaco.Range(clamp(line), 1, clamp(line), 1),
      options: { isWholeLine: true, className: "cde-line-mark" },
    }));

    // 逐处高亮：只挂 inline 类，不整行铺底，这样能看出标识符在行内的位置。
    for (const hit of occurrences) {
      const line = clamp(hit.line);
      const start = Math.max(1, hit.start);
      const end = Math.max(start + 1, hit.end);
      decorations.push({
        range: new monaco.Range(line, start, line, end),
        options: { inlineClassName: "cde-ident-hit" },
      });
    }

    if (targetLine !== null) {
      const line = clamp(targetLine);
      decorations.push({
        range: new monaco.Range(line, 1, line, 1),
        options: { isWholeLine: true, className: "cde-line-target" },
      });
      editor.revealLineInCenter(line, monaco.editor.ScrollType.Smooth);
      if (targetColumn !== undefined) {
        const column = Math.max(1, Math.min(targetColumn, model.getLineMaxColumn(line)));
        editor.setPosition({ lineNumber: line, column });
      }
    }

    collection.set(decorations);
  }, [ready, text, targetLine, targetColumn, markLines, occurrences]);

  return <div className="code-editor" ref={hostRef} role="group" aria-label="RTL source editor" />;
}
