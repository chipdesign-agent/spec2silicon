/** 客户端契约：错误体解析、鉴权头、文件名解析与导出包类型读取。 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  createClient,
  exportPackageKind,
  normalizeBaseUrl,
  parseFilename,
} from "./client";

interface FakeResponseInit {
  body?: unknown;
  status?: number;
  headers?: Record<string, string>;
  jsonThrows?: boolean;
}

function fakeResponse({
  body = null,
  status = 200,
  headers = {},
  jsonThrows = false,
}: FakeResponseInit = {}): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 503 ? "Service Unavailable" : "",
    headers: new Headers({ "content-type": "application/json", ...headers }),
    json: async () => {
      if (jsonThrows) {
        throw new SyntaxError("not json");
      }
      return body;
    },
    blob: async () => new Blob([]),
  } as unknown as Response;
}

function stubFetch(response: Response) {
  const mock = vi.fn(async () => response);
  vi.stubGlobal("fetch", mock);
  return mock;
}

describe("normalizeBaseUrl", () => {
  it("trims whitespace and trailing slashes", () => {
    expect(normalizeBaseUrl("  http://127.0.0.1:8000/ ")).toBe("http://127.0.0.1:8000");
    expect(normalizeBaseUrl("https://example.test///")).toBe("https://example.test");
  });
});

describe("parseFilename", () => {
  it("reads a quoted filename", () => {
    expect(parseFilename('attachment; filename="run-1.zip"', "fallback.zip")).toBe("run-1.zip");
  });

  it("prefers the RFC 5987 filename* value and decodes it", () => {
    const header = "inline; filename=\"fallback.svg\"; filename*=UTF-8''%E7%94%B5%E8%B7%AF.svg";
    expect(parseFilename(header, "fallback.svg")).toBe("电路.svg");
  });

  it("falls back when the header is missing or undecodable", () => {
    expect(parseFilename(null, "fallback.xml")).toBe("fallback.xml");
    expect(parseFilename("inline; filename*=UTF-8''%E0%A4%A", "fallback.xml")).toBe("fallback.xml");
  });
});

describe("exportPackageKind", () => {
  it("accepts only the two documented package kinds", () => {
    expect(exportPackageKind("verified")).toBe("verified");
    expect(exportPackageKind("diagnostic")).toBe("diagnostic");
    expect(exportPackageKind("other")).toBe("unknown");
    expect(exportPackageKind(null)).toBe("unknown");
  });
});

describe("createClient", () => {
  beforeEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the Bearer token and asks the app to sign out on 401", async () => {
    const onUnauthorized = vi.fn();
    const client = createClient({
      baseUrl: "http://127.0.0.1:8000",
      token: "secret-token",
      onUnauthorized,
    });
    const mock = stubFetch(
      fakeResponse({ body: { code: "UNAUTHORIZED", message: "bad token" }, status: 401 }),
    );

    await expect(client.listRuns(20)).rejects.toBeInstanceOf(ApiError);
    await expect(client.listRuns(20)).rejects.toMatchObject({
      status: 401,
      code: "UNAUTHORIZED",
      message: "bad token",
    });

    const [url, init] = mock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:8000/v2/runs?limit=20");
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer secret-token");
    expect(onUnauthorized).toHaveBeenCalled();
  });

  it("keeps the structured validation errors of a 422", async () => {
    const client = createClient({ baseUrl: "http://127.0.0.1:8000" });
    const body = {
      code: "INVALID_REQUEST",
      message: "request rejected",
      context: {
        errors: [{ loc: ["body", "options", "synth"], msg: "schematic requires synth", type: "value_error" }],
      },
    };
    stubFetch(fakeResponse({ body, status: 422 }));

    await expect(client.createRun({} as never)).rejects.toMatchObject({
      status: 422,
      code: "INVALID_REQUEST",
      context: body.context,
    });
  });

  it("falls back to the HTTP status when the body is not JSON", async () => {
    const client = createClient({ baseUrl: "http://127.0.0.1:8000" });
    stubFetch(fakeResponse({ status: 503, jsonThrows: true }));

    await expect(client.listRuns(20)).rejects.toMatchObject({
      status: 503,
      code: "HTTP_503",
      message: "503 Service Unavailable",
      context: null,
    });
  });

  it("clamps the run list limit to the documented range", async () => {
    const client = createClient({ baseUrl: "http://127.0.0.1:8000" });
    const mock = stubFetch(fakeResponse({ body: { items: [], total: 0 } }));

    await client.listRuns(5000);
    expect((mock.mock.calls[0] as unknown as [string])[0]).toBe("http://127.0.0.1:8000/v2/runs?limit=200");
  });

  it("returns the package kind read from the export response header", async () => {
    const client = createClient({ baseUrl: "http://127.0.0.1:8000" });
    stubFetch(
      fakeResponse({
        status: 200,
        headers: {
          "content-disposition": 'attachment; filename="run-1.zip"',
          "x-export-package": "diagnostic",
          "x-artifact-checksum": "sha256:deadbeef",
        },
      }),
    );

    const exported = await client.exportRun("run-1");
    expect(exported.packageKind).toBe("diagnostic");
    expect(exported.filename).toBe("run-1.zip");
    expect(exported.checksum).toBe("sha256:deadbeef");
  });

  it("passes the artifact version through the query string", async () => {
    const client = createClient({ baseUrl: "http://127.0.0.1:8000" });
    const mock = stubFetch(
      fakeResponse({
        status: 200,
        headers: { "content-disposition": 'inline; filename="netlist.v"' },
      }),
    );

    await client.fetchArtifact("run-1", {
      name: "netlist",
      version: 2,
      filename: "netlist.v",
      media_type: "text/plain",
    });
    expect((mock.mock.calls[0] as unknown as [string])[0]).toBe(
      "http://127.0.0.1:8000/v2/runs/run-1/artifacts/netlist?version=2",
    );
  });
});
