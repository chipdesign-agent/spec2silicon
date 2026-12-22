import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { WorkspaceClient } from "../../api/workspace";
import { I18nProvider } from "../../i18n/I18nContext";
import { PhysicalRiskPanel } from "./PhysicalRiskPanel";

const evidence = {
  run_id: "run1", revision_id: "rev1", status: "succeeded", report_checksum: null, signoff: false,
  facts: [{ id: "setup_ws_ns", value: -0.3, unit: "ns" }],
  findings: [
    { category: "setup", state: "risk", explanation: "Negative slack", evidence: ["setup_ws_ns"] },
    { category: "thermal", state: "unknown", explanation: "No map", evidence: [] },
  ],
};

it("shows reported timing and unknown thermal risk, then asks only on submission", async () => {
  const ask = vi.fn().mockResolvedValue({ evidence, mode: "live", provenance: "configured", advice: {
    summary: "Check timing", items: [{ title: "Review path", explanation: "Slack is negative",
      next_step: "Inspect STA", evidence: ["setup_ws_ns"] }],
  } });
  const api = { physicalRisk: vi.fn().mockResolvedValue(evidence), physicalRiskAdvice: ask,
    physicalAttachments: vi.fn().mockResolvedValue([]) } as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1" /></I18nProvider>);
  expect(await screen.findByText("setup_ws_ns: -0.3 ns")).toBeTruthy();
  expect(screen.getByText("Unknown")).toBeTruthy();
  expect(ask).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "Review timing" } });
  fireEvent.click(screen.getByRole("button", { name: "Request AI review" }));
  expect(await screen.findByText("Review path")).toBeTruthy();
  expect(ask).toHaveBeenCalledWith("design1", "run1", "Review timing", false, expect.any(AbortSignal));
  const answer = screen.getByText("Review path").closest('[role="status"]') as HTMLElement;
  fireEvent.click(within(answer).getByRole("button", { name: "Ask for changes" }));
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toContain("Check timing");
  fireEvent.click(screen.getByRole("button", { name: "Suggest changes" }));
  expect(ask).toHaveBeenLastCalledWith("design1", "run1",
    expect.stringContaining("Review timing"), false, expect.any(AbortSignal), false,
    {intent:"change",region_context:null});
});

it("keeps timing diagnostics, gates local data and starts exactly one confirmed trial", async () => {
  const region = { bbox_dbu: { minX: 0, minY: 0, maxX: 500, maxY: 500 },
    um_per_dbu: 0.001, def_checksum: "a".repeat(64) };
  const context = { region, cells: 1, nets: 1, wires: 1, pins: 0, origins_per_um2: 4,
    wire_um: 0.4, instances: [{instance: "u1", cell: "buf"}], net_names: ["clk"], pin_names: [],
    selected: [], highlighted_net: "clk", diagnostics: ["setup -0.3 ns", "grid · overflow"], partial: false };
  const proposal = { baseline_run_id: "run1", revision_id: "rev1", design_id: "design1", region,
    top: "chip", platform: "test", rtl_path: "chip.v", clock_port: "clk",
    before: {core_utilization: 50, clock_period_ns: 2}, after: {core_utilization: 45, clock_period_ns: 2} };
  const ask = vi.fn().mockResolvedValue({proposal, evidence, advice: {summary: "Trial", items: []}});
  const submitOrfs = vi.fn().mockResolvedValue({runId: "run2"});
  const onSubmitted = vi.fn();
  const api = { physicalRisk: vi.fn().mockResolvedValue(evidence), physicalRiskAdvice: ask, submitOrfs,
    physicalAttachments: vi.fn().mockResolvedValue([]) } as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1"
    canManage region={context} changeRequest={1} onSubmitted={onSubmitted}/></I18nProvider>);
  fireEvent.change(await screen.findByRole("textbox"), {target: {value: "Reduce congestion"}});
  const suggest = screen.getByRole("button", {name: "Suggest changes"});
  fireEvent.click(suggest);
  const confirm = {name: "Confirm & start ORFS run"};
  await screen.findByRole("button", confirm);
  expect(ask.mock.calls[0]?.[6]).toEqual({intent: "change", region_context: {...context, diagnostics: ["setup -0.3 ns"]}});
  fireEvent.click(screen.getByLabelText("Include local area or overflow summaries"));
  expect(screen.queryByRole("button", confirm)).toBeNull();
  fireEvent.click(suggest);
  const button = await screen.findByRole("button", confirm);
  expect(ask.mock.calls[1]?.[6].region_context).toEqual(context);
  expect(submitOrfs).not.toHaveBeenCalled();
  fireEvent.click(button);
  fireEvent.click(button);
  await waitFor(() => expect(onSubmitted).toHaveBeenCalledWith({runId: "run2"}));
  expect(submitOrfs).toHaveBeenCalledTimes(1);
  expect(submitOrfs).toHaveBeenCalledWith(expect.objectContaining({...proposal.after, change: {confirmed: true, proposal}}));
});

it.each(['padding','blockage','move','macro'])('confirms only the previewed %s constraint', async kind => {
  const region = {bbox_dbu:{minX:0,minY:0,maxX:500,maxY:500},um_per_dbu:0.001,def_checksum:'a'.repeat(64)};
  const context = {region,cells:1,nets:0,wires:0,pins:0,origins_per_um2:4,wire_um:0,instances:[{instance:'u1',cell:'buf'}],
    net_names:[],pin_names:[],selected:[],highlighted_net:null,diagnostics:[],partial:false};
  const placement = kind==='padding' ? {kind,sites:1} : kind==='blockage' ? {kind} : {kind,instance:'u1',x_um:1,y_um:2};
  const before = {core_utilization:70,clock_period_ns:2};
  const proposal = {baseline_run_id:'run1',revision_id:'rev1',design_id:'design1',region,placement,before,after:before,
    top:'chip',platform:'test',rtl_path:'chip.v',clock_port:'clk'};
  const manualPlacement = vi.fn().mockResolvedValue({proposal,evidence,advice:{summary:'Local',items:[]}});
  const submitOrfs = vi.fn().mockResolvedValue({runId:'run2'});
  const api = {physicalRisk:vi.fn().mockResolvedValue(evidence),physicalAttachments:vi.fn().mockResolvedValue([]),
    manualPlacement,submitOrfs} as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1"
    canManage region={context} changeRequest={1} onSubmitted={vi.fn()}/></I18nProvider>);
  fireEvent.change(await screen.findByLabelText(/Local constraint/),{target:{value:kind}});
  if(kind==='move'||kind==='macro') {
    fireEvent.change(screen.getByLabelText(/Instance/),{target:{value:'u1'}});
    fireEvent.change(screen.getByLabelText('X (µm)'),{target:{value:'1'}});
    fireEvent.change(screen.getByLabelText('Y (µm)'),{target:{value:'2'}});
  }
  fireEvent.click(screen.getByText('Preview placement'));
  const confirm = await screen.findByText('Confirm & start ORFS run');
  expect(manualPlacement).toHaveBeenCalledWith('design1','run1',region,placement,expect.any(AbortSignal));
  expect(submitOrfs).not.toHaveBeenCalled();
  fireEvent.click(confirm);
  expect(submitOrfs).toHaveBeenCalledWith(expect.objectContaining({change:{confirmed:true,proposal}}));
});

it('shows the RTL diff and commits only on explicit confirmation', async () => {
  const rtl_preview = {baseline:{baseline_run_id:'run1',revision_id:'rev1',design_id:'design1',rtl_path:'chip.v'},
    edit:{original:'wire a;',replacement:'wire b;'}};
  const commitPhysicalRtl = vi.fn().mockResolvedValue({revision_id:'rev2'});
  const api = {physicalRisk:vi.fn().mockResolvedValue(evidence),physicalAttachments:vi.fn().mockResolvedValue([]),
    physicalRiskAdvice:vi.fn().mockResolvedValue({rtl_preview,evidence,advice:{summary:'Edit',items:[]}}),
    commitPhysicalRtl} as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1"
    canManage changeRequest={1}/></I18nProvider>);
  fireEvent.click(await screen.findByLabelText(/Send up to 12 KB/));
  fireEvent.change(screen.getByRole('textbox'),{target:{value:'Edit RTL'}});
  fireEvent.click(screen.getByText('Suggest changes'));
  expect(await screen.findByText('wire b;')).toBeTruthy();
  expect(screen.getByText('wire a;')).toBeTruthy();
  expect(commitPhysicalRtl).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText('Confirm & create revision'));
  expect(await screen.findByText('Revision · rev2')).toBeTruthy();
  expect(commitPhysicalRtl).toHaveBeenCalledWith('design1','run1',rtl_preview);
});

it("previews only the manual delta and invalidates stale or mismatched settings", async () => {
  const region = {bbox_dbu: {minX: 1, minY: 2, maxX: 5, maxY: 6}, um_per_dbu: 0.001,
    def_checksum: `sha256:${"a".repeat(64)}`};
  const context = {region, cells: 0, nets: 0, wires: 0, pins: 0, origins_per_um2: 0, wire_um: 0,
    instances: [], net_names: [], pin_names: [], selected: [], highlighted_net: null, diagnostics: [], partial: false};
  const proposal = {baseline_run_id: "run1", revision_id: "rev1", design_id: "design1", region,
    top: "chip", platform: "test", rtl_path: "chip.v", clock_port: "clk",
    before: {core_utilization: 50, clock_period_ns: 2}, after: {core_utilization: 49, clock_period_ns: 2}};
  const manualPhysicalTrial = vi.fn().mockResolvedValue({proposal, evidence, mode: "no AI",
    provenance: "Manual ORFS", advice: {summary: "Manual preview", items: []}});
  const api = {physicalRisk: vi.fn().mockResolvedValue(evidence), physicalAttachments: vi.fn().mockResolvedValue([]),
    manualPhysicalTrial, physicalRiskAdvice: vi.fn(), submitOrfs: vi.fn()} as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1"
    canManage region={context} changeRequest={1} onSubmitted={vi.fn()}/></I18nProvider>);
  const preview = await screen.findByText("Preview manual trial");
  fireEvent.click(preview);
  const confirm = await screen.findByText("Confirm & start ORFS run");
  expect(manualPhysicalTrial).toHaveBeenCalledWith("design1", "run1", region, -1, expect.any(AbortSignal));
  fireEvent.change(screen.getByLabelText(/Core utilization change/), {target: {value: "-2"}});
  expect(confirm.isConnected).toBe(false);
  fireEvent.click(preview);
  expect(await screen.findByText("Trial settings mismatch")).toBeTruthy();
  expect(api.physicalRiskAdvice).not.toHaveBeenCalled();
  expect(api.submitOrfs).not.toHaveBeenCalled();
});

it("explains when no physical run is selected", () => {
  const api = { physicalRisk: vi.fn() } as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="" /></I18nProvider>);
  expect(screen.getByText(/Select a physical run/)).toBeTruthy();
  expect(api.physicalRisk).not.toHaveBeenCalled();
});

it("routes plain language to a whole-design change preview and discards it on reselection", async () => {
  const proposal = { baseline_run_id: "run1", revision_id: "rev1", design_id: "design1", region: null,
    top: "chip", platform: "test", rtl_path: "chip.v", clock_port: "clk",
    before: {core_utilization: 50, clock_period_ns: 2}, after: {core_utilization: 45, clock_period_ns: 2} };
  const ask = vi.fn().mockResolvedValue({proposal, evidence, advice: {summary: "Trial", items: []}});
  const api = {physicalRisk:vi.fn().mockResolvedValue(evidence),physicalAttachments:vi.fn().mockResolvedValue([]),
    physicalRiskAdvice:ask,submitOrfs:vi.fn()} as unknown as WorkspaceClient;
  const panel = (region: import("../../api/physicalRisk").RegionContext | null) =>
    <I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1"
      canManage region={region} onSubmitted={vi.fn()}/></I18nProvider>;
  const view = render(panel(null));
  fireEvent.change(await screen.findByRole("textbox"), {target:{value:"帮我降低核心利用率"}});
  fireEvent.click(screen.getByRole("button",{name:"Suggest changes"}));
  await screen.findByText("Confirm & start ORFS run");
  expect(ask.mock.calls[0]?.[6]).toEqual({intent:"change",region_context:null});
  view.rerender(panel(testSelection()));
  expect(screen.queryByText("Confirm & start ORFS run")).toBeNull();
  expect(screen.getByText("Trial")).toBeTruthy();
  expect(api.submitOrfs).not.toHaveBeenCalled();
});

function testSelection() {
  return {region:{bbox_dbu:{minX:10,minY:10,maxX:20,maxY:20},um_per_dbu:0.001,def_checksum:"sha256:"+"a".repeat(64)},
    cells:0,nets:0,wires:0,pins:0,origins_per_um2:0,wire_um:0,instances:[],net_names:[],pin_names:[],
    selected:[],highlighted_net:null,diagnostics:[],partial:false};
}

it("locates before requesting a proposal and never silently falls back to the whole design", async () => {
  const locate = vi.fn().mockReturnValueOnce(false).mockReturnValue(true);
  const ask = vi.fn().mockResolvedValue({evidence, advice:{summary:"Routing analysis",items:[]}});
  const api = {physicalRisk:vi.fn().mockResolvedValue(evidence),physicalAttachments:vi.fn().mockResolvedValue([]),
    physicalRiskAdvice:ask,submitOrfs:vi.fn()} as unknown as WorkspaceClient;
  const panel = (selected: boolean) => <I18nProvider initialLang="en"><PhysicalRiskPanel api={api}
    designId="design1" runId="run1" locate={locate} region={selected ? testSelection() : null} /></I18nProvider>;
  const view = render(panel(false));
  const prompt = "帮我优化右上角的布线";
  fireEvent.change(await screen.findByRole("textbox"), {target:{value:prompt}});
  const button = screen.getByRole("button",{name:"Locate target"});
  fireEvent.click(button);
  expect(screen.getByText(/Load a verified/)).toBeTruthy();
  fireEvent.click(button);
  expect(locate).toHaveBeenCalledWith("NE");
  view.rerender(panel(true));
  expect(ask).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button",{name:"Suggest changes"}));
  await screen.findByText("Routing analysis");
  expect(ask).toHaveBeenCalledWith("design1","run1",prompt,false,expect.any(AbortSignal),false,
    {intent:"change",region_context:testSelection()});
  expect(api.submitOrfs).not.toHaveBeenCalled();
});

it("keeps a follow-up in the current conversation without replaying history after a sharing change", async () => {
  const ask = vi.fn().mockResolvedValue({evidence, advice:{summary:"Inspect the reset path",items:[]}});
  const api = {physicalRisk:vi.fn().mockResolvedValue(evidence),physicalAttachments:vi.fn().mockResolvedValue([]),
    physicalRiskAdvice:ask} as unknown as WorkspaceClient;
  render(<I18nProvider initialLang="en"><PhysicalRiskPanel api={api} designId="design1" runId="run1"/></I18nProvider>);
  const input = await screen.findByRole("textbox");
  const submit = screen.getByRole("button",{name:"Request AI review"});
  fireEvent.change(input,{target:{value:"帮我检查当前设计"}});
  fireEvent.click(submit);
  await screen.findByText("Inspect the reset path");
  fireEvent.change(input,{target:{value:"为什么要看这个？"}});
  fireEvent.click(submit);
  await waitFor(() => expect(ask.mock.calls[1]?.[2]).toContain("Inspect the reset path"));
  await waitFor(() => expect((input as HTMLTextAreaElement).disabled).toBe(false));
  fireEvent.click(screen.getByLabelText(/Send up to 12 KB/));
  fireEvent.click(screen.getByLabelText(/Send up to 12 KB/));
  fireEvent.change(input,{target:{value:"为什么要看这个？"}});
  fireEvent.click(submit);
  await waitFor(() => expect(ask.mock.calls[2]?.[2]).toBe("为什么要看这个？"));
});
