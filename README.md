<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-white.png">
    <img src="docs/assets/logo-black.png" alt="ChipDesign Agent logo" width="76">
  </picture>
</p>

<h1 align="center">ChipDesign</h1>

<p align="center">
  <b>English</b> | <a href="README.zh-CN.md">简体中文</a>
</p>

**ChipDesign** is a browser-based EDA workbench that covers RTL design, verification and physical implementation in one environment: a 2D/3D RTL block canvas, a DEF/GDS layout viewer, a versioned DAG flow engine with selectable EDA tools, and an AI copilot that works from the current canvas selection and the project's real run reports.

### RTL canvas

- Module hierarchy tree plus a block/net diagram canvas with 2D/3D switching; every view is pinned to a specific RTL revision.
- Inspect driver/load, bus bit mapping and cross-hierarchy traces directly on the canvas to locate signal sources and loads.
- Select a block or net and ask the copilot how to improve the design; the request carries the selected hierarchy, revision and connectivity, so the answer refers to real signals and structure instead of a generic checklist.

![RTL canvas design workbench](docs/screenshots/rtl-canvas.png)

### Physical design viewer

- Load a full-chip DEF/GDS (tested with 109k shapes) and inspect it in 2D or 3D with layer visibility, view presets, measurement and box selection; large layouts are rendered with tile aggregation.
- Inspect placement, routing, layers and instance properties; compare runs and open the layout analysis panel for the current run.
- Box-select cells, nets or wires on the layout to request physical changes. Proposals are versioned, require approval before execution and are bounded by budget. Open-source ORFS results are marked `signoff: false`.

![Physical design 3D layout view](docs/screenshots/physical-design-3d-view.png)

### Full IC flow with selectable EDA tools

- Specification, RTL revisions, simulation, formal/lint, synthesis, coverage and place-and-route are orchestrated as an editable DAG; every run is pinned to a workflow version and a design revision so it can be traced afterwards.
- Tools are registered by capability and chosen per stage — simulator, formal solver, synthesizer, P&R backend — so tools can be swapped per task without rewriting the flow. Preflight reports `NOT_INSTALLED`, `LICENSE_UNAVAILABLE` or `UNSUPPORTED` instead of passing silently.
- EDA jobs are queued uniformly and run in isolated containers with CPU, memory and process limits (3 concurrent by default, hard cap 32), with cancellation, retry and takeover when an executor is lost. Memory usage and OOM events are visible in real time.

### AI analysis over run reports

- All evidence comes from tool-generated reports: Cocotb `results.xml`, coverage `coverage.dat`, `sby` status/log and OpenROAD `report_*.rpt`; reports and artifacts are immutable and checksummed.
- A failed simulation is first attributed to design, test or environment, then a fix is proposed; after approval a child regression run is created while the failed parent and its evidence are preserved.
- Across runs, the copilot reads existing reports to iterate on the design: candidate workflow improvements are previewed and checked before adoption, and physical optimization proposals are versioned, budgeted, approvable and cancellable. AI cannot modify acceptance criteria or change a workflow that is currently executing.

### Current limitations

- This is not a signoff tool; open-source back-end and physical optimization results are marked `signoff: false`.
- Simulation pass/fail is determined only by the result file the simulator actually produces. Formal verification, lint, synthesis and back-end results cannot replace it.
- SSO integration, commercial EDA license environments and cluster deployment are not finished yet.

For the full overview see [docs/project-intro.md](docs/project-intro.md); for development, run and deployment instructions see [DEVELOPMENT.md](DEVELOPMENT.md).
