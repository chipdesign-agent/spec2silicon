# Remote EDA provider MCP contract

`protocol=mcp` uses MCP Streamable HTTP and is separate from
`protocol=http`, which uses the existing CDA JSON bridge (`x-cda-operation`).
The MCP client initializes a session, checks `tools/list`, and calls one
registered tool. URL approval, DNS checks, credentials, time limits, response
limits, and redaction continue through `ProtocolGateway` and
`BridgeHttpTransport`.

## Required MCP tools

The server must expose these seven exact tool names. Each invoked tool must
declare an object input schema with a required object argument named `request`
and return a structured JSON object (MCP
`structuredContent`, or a single text item containing JSON):

| Tool | `request` payload | Result contract |
|---|---|---|
| `chipdesign_eda_discover` | Empty object | Provider identity, protocol reachability, license state, and registered EDA capabilities |
| `chipdesign_eda_submit` | Versioned `SubmitRequest` | Remote job ID and echoed attempt identity |
| `chipdesign_eda_query` | `{ "remote_job_id": "..." }` | Job state and, when complete, native report reference plus checksum |
| `chipdesign_eda_cancel` | `{ "remote_job_id": "..." }` | Cancellation state |
| `chipdesign_eda_logs` | `{ "remote_job_id": "..." }` | `{ "text": "..." }` |
| `chipdesign_eda_collect` | `{ "remote_job_id": "..." }` | Raw files and echoed input digest |
| `chipdesign_eda_reconcile` | Idempotency key and attempt identity | Reconciled jobs for safe recovery after an uncertain submit |

The client checks the selected tool's `inputSchema` during `tools/list`; a
matching name with a missing or incompatible schema is reported as unsupported
before the tool call. The request/result schemas are the Pydantic contracts in
`app/tools/eda/remote_adapter.py`. They preserve identity digests, idempotency,
fencing, checksums, and report provenance. The EDA MCP service owns the actual
vendor tool invocation and Cocotb environment; it must return the original
`results.xml` and related artifacts for ChipDesign's normal evidence checks.

## Trust boundary

- `tools/list` is used only to confirm the fixed operation tools. The agent
  never chooses or invokes an arbitrary discovered tool or shell command.
- A connection probe establishes protocol/authentication/tool availability;
  it does not run simulation and cannot report simulation PASS.
- Remote `PASS`, process exit code, or MCP tool success is not sufficient.
  Simulation PASS still requires matching input identities and a valid native
  `results.xml` parsed by the existing verifier.
- Vendor-native MCP servers with different tool names or argument schemas need
  an explicit vendor adapter. The current adapter does not guess mappings for
  Questa, VCS, Xcelium, Calibre, or other vendor-specific tools.
- `protocol=http` remains available for deployments implementing the legacy
  CDA operation bridge. `rpc` remains unsupported by the provider adapter.

The wire lifecycle follows MCP Streamable HTTP initialization and tool
discovery. See the [MCP transport specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)
and [MCP lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle).
