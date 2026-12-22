import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { IdeDesignClient, IdeDesignCreate, IdeTemplateList, TemplateAdvice, TemplateConfig, TemplatePreview, TemplateSuggestion } from "../../api/ideDesigns";
import { useAbortableLoad, type AsyncState } from "../../hooks/useAbortableLoad";
import { useAction } from "../../hooks/useAction";
import { useOperationKey } from "../../hooks/useOperationKey";
import { useI18n } from "../../i18n/I18nContext";
import { CapabilityNotice } from "../CapabilityNotice";
import { ZipImportPanel } from "./ZipImportPanel";
import "./NewDesign.css";

type Source = "ai" | "template" | "import" | "blank";
type Translate = (en: string, zh: string) => string;

function Review({ view: v, suggestion, tr }: { view: TemplatePreview; suggestion: TemplateSuggestion | null; tr: Translate }) {
  const tests = v.visible_tests + v.hidden_tests;
  return <div className="nd-review">
    <div className="nd-row"><strong>{v.top}</strong><code>v{v.version} · {v.package}</code>
      <span>{tr("Simulation pending", "未仿真")}</span></div>
    <p>{v.package === "legacy" ? tr("Commit a revision to run managed verification.", "提交版本后可运行托管验证。")
      : v.package === "experimental" ? tr("Outside the registered test matrix. Supply independent verification.", "不在登记测试矩阵内，需另配验证。")
      : tr("Enhanced package available. Web simulation only supports legacy.", "有增强验证包，网页托管仿真仅支持 legacy。")}</p>
    {v.lint_receipt ? <details><summary>Verilator · {tr("Static lint checked on matching RTL", "同版 RTL 已做静态检查")}</summary>
      <pre>{v.lint_receipt}</pre></details> : <p>{tr("No matching lint report", "暂无匹配的静态检查报告")}</p>}
    {v.diff && <details open><summary>{tr("Review RTL changes", "检查 RTL 修改")}</summary><pre>{v.diff}</pre></details>}
    <details><summary>{tr("Interface", "接口")} · {v.ports.length} {tr("ports", "个端口")}　{v.clocks.join(" / ")}</summary>
      <table><thead><tr><th>{tr("Signal","信号")}</th><th>{tr("Direction","方向")}</th><th>bit</th></tr></thead>
        <tbody>{v.ports.map(p => <tr key={p.name}><td><code>{p.name}</code></td><td>{p.direction}</td><td>{p.width}</td></tr>)}</tbody></table>
    </details>
    <details><summary>{v.path} · {tr("RTL preview", "源码预览")}</summary><pre>{v.rtl}</pre></details>
    <details><summary>{tr("Verification plan", "验证计划")} · {v.cases.length} {tr("scenarios", "个场景")} · {tests} {tr("registered tests", "项登记测试")}</summary>
      <p>verification/plan.json · {tr("Planned only. No simulation, CDC, formal or PPA results attached.", "仅为计划，未附仿真、CDC、形式验证或 PPA 结果。")}</p>
      <strong>{tr("Requirements", "功能要求")}</strong><ul>{v.requirements.map((r,i) => <li key={i}>{r}</li>)}</ul>
      <strong>{tr("Boundary checks", "边界检查")}</strong><ul>{v.cases.map((r,i) => <li key={i}>{r}</li>)}</ul>
      {v.formal.length > 0 && <p>{tr("Formal tasks", "形式任务")} · {v.formal.join(", ")}</p>}
    </details>
    {suggestion && <details open><summary>{tr("Candidate verification files · not executed", "候选验证文件 · 不会自动执行")}</summary>
      <ul>{suggestion.cases.map((c,i) => <li key={i}>{c}</li>)}</ul>
      <details><summary>verification/candidate_tb.sv</summary><pre>{suggestion.testbench}</pre></details>
      <details><summary>verification/candidate_sva.sv</summary><pre>{suggestion.assertions}</pre></details>
    </details>}
    <details><summary>{tr("Source & version", "来源与版本")}</summary>
      <p>RTL · <code>{v.base_checksum}</code></p><p>Spec · <code>{v.spec_checksum}</code></p>
      <p>{tr("Preview","预览")} · <code>{v.checksum}</code></p></details>
  </div>;
}

export function NewDesign({ ide, catalog, root, close }: {
  ide: IdeDesignClient; catalog: AsyncState<IdeTemplateList>; root: string; close: () => void;
}) {
  const { lang } = useI18n();
  const tr: Translate = (en, zh) => lang === "zh" ? zh : en;
  const navigate = useNavigate();
  const ref = useRef<HTMLDialogElement>(null);
  const options = catalog.data?.builder ?? [];
  const modern = options.length > 0;
  const [mode, setMode] = useState<Source>(modern || catalog.loading ? "ai" : "blank");
  const [prompt, setPrompt] = useState("");
  const [advice, setAdvice] = useState<TemplateAdvice | null>(null);
  const [config, setConfig] = useState<TemplateConfig | null>(null);
  const [suggestion, setSuggestion] = useState<TemplateSuggestion | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [name, setName] = useState("");
  const [designKey, setDesignKey] = useState<string | null>(null);
  const [top, setTop] = useState("");
  const [suffix] = useState(() => crypto.randomUUID().slice(0, 6));
  const [target, setTarget] = useState("");
  const key = useOperationKey();
  const create = useAction();
  const ai = useAction();
  const busy = ai.busy || create.busy;
  const usesTemplate = mode === "template" || mode === "ai";
  const option = options.find(o => o.template === config?.template);
  const legacy = catalog.data?.items.find(t => t.template === config?.template);
  const selection = usesTemplate && modern && config ? { config, suggestion } : null;
  const token = JSON.stringify(selection);
  const check = useAbortableLoad(async signal => selection
    ? { token, view: await ide.templatePreview(selection, signal) } : null, [ide, token]);
  const view = check.data?.token === token && !check.error && !check.loading ? check.data.view : null;
  const id = designKey ?? ((usesTemplate ? config?.template : top)?.replace(/^_+/, "").slice(0, 56) || "rtl") + "-" + suffix;
  const ready = !busy && !!id && (usesTemplate ? (modern ? !!view && (!suggestion || accepted) : !!legacy) : !!top);
  const label = mode === "blank" ? tr("Create blank RTL project","创建空白 RTL")
    : mode === "import" ? tr("Create import target","创建并选择 ZIP")
    : modern ? tr("Create design","创建设计") : tr("Create from approved template","从已批准模板创建");
  useEffect(() => {
    const dialog = ref.current!;
    if (dialog.showModal) dialog.showModal();
    else dialog.setAttribute("open", "");
    return () => dialog.close?.();
  }, []);
  useEffect(() => {
    if (mode === "ai" && !catalog.loading && !modern) setMode("blank");
  }, [catalog.loading, modern, mode]);

  function change(next: TemplateConfig | null) {
    setConfig(next);
    setSuggestion(null);
    setAccepted(false);
    setAdvice(null);
  }
  function choose(template: string) {
    const item = options.find(o => o.template === template);
    change(template ? { template, parameters: item?.defaults ?? {}, clock_period_ns: null, enhanced: false } : null);
  }
  function request(task: "select" | "match" | "verification" | "variant") {
    if (!prompt.trim() || busy) return;
    if (task === "select" || task === "match") change(null);
    void ai.perform(() => ide.templateAdvice({ task, requirement: prompt.trim(), language: lang,
      config: task === "select" || task === "match" ? undefined : config ?? undefined }), result => {
      change(result.config);
      setAdvice(result);
      setSuggestion(result.suggestion ?? null);
    });
  }
  function openOverview(design: string) {
    navigate(root + "/designs/" + encodeURIComponent(design) + "/overview");
  }
  function submit(data: FormData) {
    if (!ready) return;
    const field = (k: string) => String(data.get(k) ?? "").trim();
    const common = { schema: 1 as const, design_key: id, display_name: name.trim(),
      description: field("description"), category: field("category"),
      tags: field("tags").split(/[,，]/).map(tag => tag.trim()).filter(Boolean) };
    const body: IdeDesignCreate = selection && view
      ? { ...common, mode: "builder", builder: { ...selection, checksum: view.checksum } }
      : usesTemplate ? { ...common, mode: "template", template: config?.template }
      : { ...common, mode: "empty", top_module: top.trim() };
    void create.perform(() => ide.createDesign(body, key.get(JSON.stringify(body))), ({ body: result }) => {
      key.clear();
      if (mode === "import") setTarget(result.design_id);
      else openOverview(result.design_id);
    });
  }
  const tabs: [Source,string][] = [
    ["ai",tr("AI builder","AI 创建")], ["template",modern ? tr("Templates","模板库") : tr("Approved template","已批准模板")],
    ["import",tr("Import ZIP","导入 ZIP")], ["blank",tr("Blank RTL","空白 RTL")],
  ];
  const examples = [tr("32-bit asynchronous FIFO, depth 16","跨时钟域 32 位 FIFO，深度 16"),
    tr("AXI4-Lite to APB bridge","AXI4-Lite 转 APB 桥"), tr("UART serial interface","UART 串口")];
  return <dialog ref={ref} className="nd-dialog" aria-labelledby="nd-title" onCancel={e => {
    e.preventDefault(); if (!create.busy) close();
  }}>
    <section aria-labelledby="nd-title">
      <header className="nd-row"><h2 id="nd-title">{tr("Create a design","新建设计")}</h2>
        <button type="button" disabled={create.busy} onClick={close} aria-label={tr("Close","关闭")}>×</button></header>
      {target ? <div className="nd-scroll"><p>{tr("Import into","导入至")} {id}</p>
        <ZipImportPanel ide={ide} designId={target} disabled={false} onApplied={() => openOverview(target)} /></div>
      : <form onSubmit={e => { e.preventDefault(); submit(new FormData(e.currentTarget)); }}>
        <div className="nd-tabs" role="tablist">{tabs.map(([source,title]) => source === "ai" && !modern ? null :
          <button key={source} role="tab" type="button" disabled={busy} aria-selected={source === mode}
            onClick={() => setMode(source)}>{title}</button>)}</div>
        <div className="nd-scroll">
          <fieldset disabled={busy}>
            {usesTemplate && modern && <details className="nd-ai" key={mode} open={mode === "ai"}>
              <summary>{tr("Describe your RTL","描述你想做的电路")}</summary>
              <div className="nd-compose">
                <textarea aria-label={tr("Requirement","设计需求")} rows={3} maxLength={1600}
                  placeholder={tr("What should the circuit do? Include clock, width or throughput goals…","需要怎样的电路？可以写功能、时钟、位宽和性能目标…")}
                  value={prompt} onChange={e => setPrompt(e.target.value)}
                  onKeyDown={e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); request("select"); } }} />
                <div className="nd-row">
                  {!config && <button type="button" disabled={!prompt.trim()} onClick={() => request("match")}>{tr("Match without AI","仅用规则匹配")}</button>}
                  {view && !suggestion && <>
                    <button type="button" disabled={!prompt.trim()} onClick={() => request("verification")}>{tr("Draft tests + SVA","生成测试与 SVA")}</button>
                    <button type="button" disabled={!prompt.trim()} onClick={() => request("variant")}>{tr("Propose variant","提出变体")}</button>
                  </>}
                  <button type="button" className="button button-primary" disabled={!prompt.trim()} onClick={() => request("select")}>
                    {ai.busy ? tr("Working…","处理中…") : tr("Recommend setup ↑","推荐配置 ↑")}</button>
                </div>
              </div>
              {!config && <div className="nd-chips">{examples.map(example => <button key={example} type="button" onClick={() => setPrompt(example)}>{example}</button>)}</div>}
              <CapabilityNotice error={ai.error} capability={tr("Template advice","模板建议")} />
              {advice && <p role="status"><strong>{advice.source === "local" ? tr("Local match · no AI","本地规则匹配 · 未调用模型生成") : advice.source}</strong>　{advice.reason}</p>}
            </details>}
            {usesTemplate ? <>
              <CapabilityNotice error={catalog.error} onRetry={catalog.refresh} capability={tr("Template catalog","模板目录")} />
              {catalog.loading && <p>{tr("Loading…","加载中…")}</p>}
              <div className="nd-grid">
                <label className="nd-wide">{modern ? tr("RTL template","RTL 模板") : tr("Approved specification","已批准规格")}
                  <select value={config?.template ?? ""} onChange={e => choose(e.target.value)}>
                    <option value="">{tr("Select a template…","选择模板…")}</option>
                    {modern ? [true,false].map(registered => <optgroup key={String(registered)} label={registered ? tr("Registered specifications","已登记规格") : tr("Experimental RTL","实验 RTL")}>
                      {options.filter(o => o.registered === registered).map(o => <option key={o.template} value={o.template}>{o.title}</option>)}</optgroup>)
                      : catalog.data?.items.map(o => <option key={o.template} value={o.template}>{o.display_name}</option>)}
                  </select>
                </label>
                {config && option && <label>{tr("Target period (ns)","目标周期 (ns)")}
                  <input type="number" min={1} max={100000} step={1} placeholder={tr("Optional","可选")} value={config.clock_period_ns ?? ""}
                    onChange={e => change({...config, clock_period_ns:e.target.value ? Number(e.target.value) : null})}/></label>}
              </div>
              {!modern && legacy && <div><p>{legacy.summary}</p>{legacy.source_files.map(path => <code key={path}>{path}</code>)}
                <p>{legacy.top_module} · {legacy.verification_package} · {legacy.ports.length} ports</p></div>}
              {option && config && <>
                <p><strong>{option.registered ? tr("Registered base","登记基型") : tr("Experimental","实验模板")}</strong>　{option.summary}</p>
                <div className="nd-grid">
                  {Object.entries(option.choices).map(([k,values]) => <label key={k}>{k}
                    <select value={config.parameters[k]} onChange={e => change({...config, parameters:{...config.parameters,[k]:Number(e.target.value)}})}>
                      {values.map(value => <option key={value}>{value}</option>)}</select></label>)}
                  {option.registered && <label>{tr("Verification package","验证包")}
                    <select value={config.enhanced ? "enhanced" : "auto"} onChange={e => change({...config, enhanced:e.target.value === "enhanced"})}>
                      <option value="auto">{tr("Automatic","自动匹配")}</option><option value="enhanced">enhanced-v1</option>
                    </select></label>}
                </div>
                {check.loading && <p role="status">{tr("Checking specification…","正在检查规格…")}</p>}
                <CapabilityNotice error={check.error} onRetry={check.refresh} capability={tr("Specification check","规格检查")} />
                {view && <Review view={view} suggestion={suggestion} tr={tr}/>}
                {suggestion && <div className="nd-row">
                  <label><input type="checkbox" checked={accepted} onChange={e => setAccepted(e.target.checked)} /> {tr("Include reviewed proposal","已审阅，纳入本次草稿")}</label>
                  <button type="button" onClick={() => change(config)}>{tr("Discard","丢弃")}</button></div>}
              </>}
            </> : <>
              <label>{tr("Top module","顶层模块")}<input required maxLength={64} value={top} placeholder="uart_top" pattern="[a-zA-Z_][a-zA-Z0-9_]*" onChange={e => setTop(e.target.value)} /></label>
              {mode === "import" && <p>{tr("Create an empty target first, then preview the ZIP before applying it.","先创建空白设计，再预览 ZIP 并确认导入。")}</p>}
            </>}
            <details className="nd-meta"><summary>{tr("Name & metadata","名称与分类")} · {name || id}</summary>
              <div className="nd-grid">
                <label>{tr("Design key","设计标识")}<input required maxLength={64} value={id} onChange={e => setDesignKey(e.target.value)}/></label>
                <label className="nd-wide">{tr("Display name","显示名称")}<input maxLength={128} value={name} onChange={e => setName(e.target.value)}/></label>
                <label>{tr("Category","分类")}<input name="category" maxLength={64}/></label>
                <label className="nd-wide">{tr("Tags","标签")}<input key={option?.template} name="tags" defaultValue={option?.template ?? ""}/></label>
                <label className="nd-full">{tr("Description","说明")}<textarea key={option?.template} name="description" maxLength={2000} rows={2} defaultValue={option?.summary ?? ""}/></label>
              </div>
            </details>
          </fieldset>
        </div>
        <footer><CapabilityNotice error={create.error} capability={tr("Design creation","创建设计")} />
          <div className="nd-row"><span>{view ? tr("Draft only · no jobs started","仅创建草稿 · 不自动运行") : ""}</span>
            <button className="button button-primary" type="submit" disabled={!ready}>{create.busy ? tr("Creating…","创建中…") : label}</button>
          </div>
        </footer>
      </form>}
    </section>
  </dialog>;
}
