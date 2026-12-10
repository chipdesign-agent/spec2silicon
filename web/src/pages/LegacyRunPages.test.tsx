import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/shared";
import type {
  EnterpriseClient,
  LegacyArtifactSummaryV3,
  LegacyMappingListV3,
  LegacyMappingV3,
  LegacyRunDetailV3,
  SessionV3,
  SpaceRefV3,
} from "../api/enterprise";
import { triggerDownload } from "../lib/download";
import { LegacyRunMapped, LegacyRunRedirect } from "./LegacyRunPages";

vi.mock("../lib/download", () => ({ triggerDownload: vi.fn() }));

const RUN_ID = "legacy-run-1";
const SPACE: SpaceRefV3 = { tenant: "acme", project: "widget", workspace: "flow" };
const ARTIFACT: LegacyArtifactSummaryV3 = {
  name: "rtl",
  version: 1,
  filename: "fifo.sv",
  size_bytes: 22,
  media_type: "text/plain",
  kind: "rtl",
};
const REPORT_ARTIFACT: LegacyArtifactSummaryV3 = {
  name: "report",
  version: 1,
  filename: "workflow_report.json",
  size_bytes: 256,
  media_type: "application/json",
  kind: "report",
};
const HISTORY: LegacyRunDetailV3 = {
  run_id: RUN_ID,
  design: "fifo",
  status: "PASSED",
  submitted_at: "2026-01-01T00:00:00Z",
  started_at: null,
  finished_at: null,
  isolation: {},
  environment: null,
  counts: "tests=1 failures=0",
  reason: null,
  provenance_status: "verified_bound",
  archive_classification: "original_public",
  report: {
    run_id: RUN_ID,
    design: "fifo",
    status: "PASSED",
    simulation_status: "PASSED",
    signoff: false,
    stages: [{ stage: "simulation", status: "PASSED", attempt: 1 }],
  },
  report_artifact: REPORT_ARTIFACT,
  errors: [],
  artifact_count: 2,
  artifacts: [ARTIFACT, REPORT_ARTIFACT],
};

const SESSION: SessionV3 = {
  subject: "user:alice",
  kind: "user",
  display_name: "Alice",
  issuer: "fixture",
  via: "session",
  expires_at: null,
  csrf_token: "csrf-token",
  roles: [],
  spaces: [{
    tenant: SPACE.tenant,
    tenant_name: "Acme",
    project: SPACE.project,
    project_name: "Widget",
    workspace: SPACE.workspace,
    workspace_name: "Flow",
    owner: "user:alice",
    visibility: "private",
    role: "developer",
  }],
};

function mapping(legacyRunId: string, space: SpaceRefV3 = SPACE): LegacyMappingV3 {
  return {
    legacy_run_id: legacyRunId,
    tenant: space.tenant,
    project: space.project,
    workspace: space.workspace,
    owner: "user:alice",
    mapped_by: "user:admin",
    note: "",
    mapped_at: "2026-01-01T00:00:00Z",
  };
}

function mappings(space: SpaceRefV3, ids: readonly string[]): LegacyMappingListV3 {
  return { items: ids.map((id) => mapping(id, space)), total: ids.length };
}

function fakeClient(options: {
  session?: SessionV3;
  legacyRuns?: (space: SpaceRefV3) => Promise<LegacyMappingListV3>;
  legacyRun?: EnterpriseClient["legacyRun"];
  downloadLegacy?: EnterpriseClient["downloadLegacy"];
  downloadLegacyExport?: EnterpriseClient["downloadLegacyExport"];
} = {}): EnterpriseClient {
  return {
    session: async () => options.session ?? SESSION,
    legacyRuns: options.legacyRuns ?? (async () => mappings(SPACE, [RUN_ID])),
    legacyRun: options.legacyRun ?? (async () => HISTORY),
    downloadLegacy: options.downloadLegacy ?? (async (
      _space: SpaceRefV3,
      _runId: string,
      artifact: { name: string; filename: string; version?: number },
    ) => ({
      blob: new Blob(["module fifo; endmodule\n"]),
      filename: artifact.filename,
      checksum: "sha256:fixture",
      version: String(artifact.version ?? 1),
    })),
    downloadLegacyExport: options.downloadLegacyExport ?? (async (
      _space: SpaceRefV3,
      runId: string,
    ) => ({
      blob: new Blob(["zip"]),
      filename: `${runId}-export.zip`,
      checksum: "sha256:fixture-zip",
      version: "1",
    })),
  } as unknown as EnterpriseClient;
}

beforeEach(() => {
  vi.mocked(triggerDownload).mockClear();
});

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname}</output>;
}

function renderRedirect(client: EnterpriseClient) {
  return render(
    <MemoryRouter initialEntries={[`/runs/${RUN_ID}`]}>
      <Routes>
        <Route path="/runs/:runId" element={<LegacyRunRedirect client={client} />} />
        <Route
          path="/workspaces/:tenant/:project/:workspace/legacy-runs/:legacyRunId"
          element={<LocationProbe />}
        />
      </Routes>
    </MemoryRouter>,
  );
}

describe("legacy run links", () => {
  it("requires a verified v3 session before resolving a mapping", async () => {
    const client = fakeClient();
    client.session = async () => {
      throw new ApiError(401, "UNAUTHENTICATED", "Sign in required", null);
    };

    renderRedirect(client);

    expect(await screen.findByRole("heading", { name: "Sign in to open a historical run" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeTruthy();
  });

  it("does not guess a workspace when no explicit mapping exists", async () => {
    renderRedirect(fakeClient({ legacyRuns: async () => mappings(SPACE, []) }));

    expect(await screen.findByRole("heading", {
      name: "Historical run needs an explicit workspace mapping",
    })).toBeTruthy();
    expect(screen.getByText(/No authorized workspace has an explicit mapping/)).toBeTruthy();
  });

  it("rejects a run claimed by more than one authorized workspace", async () => {
    const other: SpaceRefV3 = { tenant: "acme", project: "widget", workspace: "other" };
    const client = fakeClient({
      session: {
        ...SESSION,
        spaces: [...SESSION.spaces, {
          ...SESSION.spaces[0]!,
          workspace: other.workspace,
          workspace_name: "Other",
        }],
      },
      legacyRuns: async (space) => mappings(space, [RUN_ID]),
    });

    renderRedirect(client);

    expect(await screen.findByText(/More than one authorized workspace claims this run/)).toBeTruthy();
  });

  it("redirects a uniquely mapped run to its authorized workspace", async () => {
    renderRedirect(fakeClient());

    expect(await screen.findByTestId("location").then((node) => node.textContent)).toBe(
      `/workspaces/${SPACE.tenant}/${SPACE.project}/${SPACE.workspace}/legacy-runs/${RUN_ID}`,
    );
  });

  it("rechecks the mapping on a direct workspace legacy link", async () => {
    const legacyRun = vi.fn(async () => HISTORY);
    const { rerender } = render(
      <MemoryRouter>
        <LegacyRunMapped client={fakeClient({ legacyRun })} space={SPACE} runId={RUN_ID} />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Historical run" })).toBeTruthy();
    expect(screen.getByText("Public artifacts")).toBeTruthy();
    expect(screen.getByText("Public report")).toBeTruthy();
    expect(legacyRun).toHaveBeenCalledWith(SPACE, RUN_ID, expect.any(AbortSignal));

    const uncheckedRun = vi.fn(async () => HISTORY);
    rerender(
      <MemoryRouter>
        <LegacyRunMapped
          client={fakeClient({ legacyRuns: async () => mappings(SPACE, []), legacyRun: uncheckedRun })}
          space={SPACE}
          runId={RUN_ID}
        />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("heading", {
      name: "Historical run needs an explicit workspace mapping",
    })).toBeTruthy();
    expect(uncheckedRun).not.toHaveBeenCalled();
  });

  it("downloads a fixed public artifact version and the original export package", async () => {
    const artifactBlob = new Blob(["module fifo; endmodule\n"]);
    const exportBlob = new Blob(["zip"]);
    const downloadLegacy = vi.fn<EnterpriseClient["downloadLegacy"]>(async () => ({
      blob: artifactBlob,
      filename: ARTIFACT.filename,
      checksum: "sha256:rtl",
      version: "1",
    }));
    const downloadLegacyExport = vi.fn<EnterpriseClient["downloadLegacyExport"]>(async () => ({
      blob: exportBlob,
      filename: `${RUN_ID}-export.zip`,
      checksum: "sha256:export",
      version: "1",
    }));
    const client = fakeClient({ downloadLegacy, downloadLegacyExport });

    render(
      <MemoryRouter>
        <LegacyRunMapped client={client} space={SPACE} runId={RUN_ID} />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole("button", { name: `Download ${ARTIFACT.filename}` }));
    expect(await screen.findByText(`Downloaded ${ARTIFACT.filename}`)).toBeTruthy();
    expect(downloadLegacy).toHaveBeenCalledWith(SPACE, RUN_ID, ARTIFACT);
    expect(vi.mocked(triggerDownload)).toHaveBeenNthCalledWith(1, artifactBlob, ARTIFACT.filename);

    fireEvent.click(screen.getByRole("button", { name: "Download export package" }));
    expect(await screen.findByText(`Downloaded ${RUN_ID}-export.zip`)).toBeTruthy();
    expect(downloadLegacyExport).toHaveBeenCalledWith(SPACE, RUN_ID);
    expect(vi.mocked(triggerDownload)).toHaveBeenNthCalledWith(2, exportBlob, `${RUN_ID}-export.zip`);
  });
});
