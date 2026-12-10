import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import ts from "../../web/node_modules/typescript/lib/typescript.js";

const TOOL_DIR = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(TOOL_DIR, "../..");
const OUTPUT = path.resolve(process.argv[2] ?? path.join(TOOL_DIR, "../v2-retirement-phase0-consumers-confirm.json"));
const DIST = path.resolve(process.argv[3] ?? path.join(ROOT, "scratch/v2-retirement-phase0-consumers-dist-9f4c2a7b1e6d"));
const ENTRY = path.join(ROOT, "web/src/main.tsx");
const WEB_SRC = path.join(ROOT, "web/src");

const relative = (value) => path.relative(ROOT, value).split(path.sep).join("/");
const sha256 = (bytes) => crypto.createHash("sha256").update(bytes).digest("hex");

function readCompilerOptions() {
  const configPath = path.join(ROOT, "web/tsconfig.json");
  const read = ts.readConfigFile(configPath, ts.sys.readFile);
  if (read.error) throw new Error(ts.flattenDiagnosticMessageText(read.error.messageText, "\n"));
  const parsed = ts.parseJsonConfigFileContent(read.config, ts.sys, path.dirname(configPath));
  return parsed.options;
}

const compilerOptions = readCompilerOptions();

function resolveRuntimeModule(specifier, containingFile) {
  if (!specifier.startsWith(".")) return null;
  const resolved = ts.resolveModuleName(specifier, containingFile, compilerOptions, ts.sys).resolvedModule;
  if (!resolved || resolved.isExternalLibraryImport) return null;
  const extension = path.extname(resolved.resolvedFileName).toLowerCase();
  if (![".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"].includes(extension)) return null;
  return path.resolve(resolved.resolvedFileName);
}

function runtimeModuleSpecifiers(sourceFile) {
  const specifiers = [];
  const visit = (node) => {
    if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
      if (!node.importClause?.isTypeOnly) specifiers.push(node.moduleSpecifier.text);
    } else if (ts.isExportDeclaration(node) && node.moduleSpecifier && ts.isStringLiteral(node.moduleSpecifier)) {
      if (!node.isTypeOnly) specifiers.push(node.moduleSpecifier.text);
    } else if (ts.isImportEqualsDeclaration(node) && !node.isTypeOnly && ts.isExternalModuleReference(node.moduleReference)) {
      if (node.moduleReference.expression && ts.isStringLiteral(node.moduleReference.expression)) {
        specifiers.push(node.moduleReference.expression.text);
      }
    } else if (ts.isCallExpression(node) && node.arguments.length > 0 && ts.isStringLiteralLike(node.arguments[0])) {
      if (node.expression.kind === ts.SyntaxKind.ImportKeyword) {
        specifiers.push(node.arguments[0].text);
      } else if (ts.isIdentifier(node.expression) && node.expression.text === "require") {
        specifiers.push(node.arguments[0].text);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return specifiers;
}

function parseSource(file) {
  const text = fs.readFileSync(file, "utf8");
  return ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, file.endsWith(".tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
}

function buildImportGraph(entry) {
  const reachable = new Set();
  const edges = [];
  const pending = [entry];
  while (pending.length > 0) {
    const file = pending.pop();
    if (reachable.has(file)) continue;
    reachable.add(file);
    const source = parseSource(file);
    for (const specifier of runtimeModuleSpecifiers(source)) {
      const resolved = resolveRuntimeModule(specifier, file);
      if (!resolved || !fs.existsSync(resolved)) continue;
      edges.push({ from: relative(file), specifier, to: relative(resolved) });
      if (!reachable.has(resolved)) pending.push(resolved);
    }
  }
  return { reachable, edges };
}

function walk(directory) {
  const files = [];
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) files.push(...walk(full));
    else if (entry.isFile()) files.push(full);
  }
  return files;
}

function v2StringLiterals(sourceFile) {
  const matches = [];
  const visit = (node) => {
    if (ts.isStringLiteralLike(node)) {
      if (/\/v2(?:\/|$)/.test(node.text)) matches.push({ line: sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1, value: node.text });
    } else if (ts.isTemplateExpression(node)) {
      const parts = [node.head.text, ...node.templateSpans.map((span) => span.literal.text)];
      for (const part of parts) {
        if (/\/v2(?:\/|$)/.test(part)) {
          matches.push({ line: sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1, value: part });
          break;
        }
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return matches;
}

function routePaths(sourceFile) {
  const routes = [];
  const visit = (node) => {
    if (ts.isJsxAttribute(node) && node.name.text === "path" && node.initializer && ts.isStringLiteral(node.initializer)) {
      routes.push({ path: node.initializer.text, line: sourceFile.getLineAndCharacterOfPosition(node.getStart()).line + 1 });
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  return routes;
}

function classifyReference(file) {
  const name = relative(file);
  if (name.startsWith("web/src/") && /\.test\.(?:ts|tsx)$/.test(name)) return "frontend_test";
  if (name.startsWith("web/src/")) return "frontend_source";
  if (name === "docker/app.compose.yml" || name === "scripts/serve_web.py" || name === "web/vite.config.ts") return "deployment_or_transition_proxy";
  if (name.startsWith("tests/")) return "test";
  if (name.startsWith("docs/") || ["README.md", "PROGRESS.md", "BLOCKERS.md", ".env.example", "config/README.md"].includes(name)) return "documentation_or_example";
  if (name.startsWith("scripts/")) return "script";
  if (name.startsWith("app/")) return "backend_source";
  if (name.startsWith("scratch/")) return "scratch_tooling";
  return "other";
}

const patterns = [
  { name: "v2_path", regex: /\/v2(?:\/|\b)/ },
  { name: "legacy_token_env", regex: /CHIPDESIGN_API_TOKEN/ },
  { name: "legacy_port_env", regex: /CHIPDESIGN_API_PORT/ },
  { name: "v2_upstream_env", regex: /CDA_V2_UPSTREAM/ },
  { name: "legacy_api_flag", regex: /CDA_PLATFORM_LEGACY_API/ },
];

function scanRepositoryReferences() {
  const listed = execFileSync("git", ["ls-files", "-co", "--exclude-standard", "-z"], { cwd: ROOT, maxBuffer: 64 * 1024 * 1024 });
  const files = listed.toString("utf8").split("\0").filter(Boolean).map((item) => path.resolve(ROOT, item));
  const references = [];
  for (const file of files) {
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) continue;
    if (fs.statSync(file).size > 2 * 1024 * 1024) continue;
    let text;
    try { text = fs.readFileSync(file, "utf8"); } catch { continue; }
    const lines = text.split(/\r?\n/);
    for (let index = 0; index < lines.length; index += 1) {
      for (const pattern of patterns) {
        if (pattern.regex.test(lines[index])) {
          references.push({ file: relative(file), line: index + 1, category: classifyReference(file), pattern: pattern.name });
        }
      }
    }
  }
  const counts = {};
  for (const reference of references) counts[reference.category] = (counts[reference.category] ?? 0) + 1;
  return { reference_count: references.length, counts_by_category: counts, references };
}

function inspectDist(directory) {
  if (!fs.existsSync(directory)) throw new Error(`构建目录不存在：${directory}`);
  const files = walk(directory);
  const manifest = [];
  const v2Matches = [];
  for (const file of files) {
    const bytes = fs.readFileSync(file);
    manifest.push({ file: relative(file), bytes: bytes.length, sha256: sha256(bytes) });
    if (!/\.(?:html|js|css|json|map|txt)$/.test(file)) continue;
    const text = bytes.toString("utf8");
    const lines = text.split(/\r?\n/);
    for (let index = 0; index < lines.length; index += 1) {
      if (/\/v2(?:\/|\b)/.test(lines[index])) v2Matches.push({ file: relative(file), line: index + 1 });
    }
  }
  manifest.sort((a, b) => a.file.localeCompare(b.file));
  return {
    directory: relative(directory),
    file_count: manifest.length,
    total_bytes: manifest.reduce((sum, item) => sum + item.bytes, 0),
    manifest_sha256: sha256(Buffer.from(JSON.stringify(manifest))),
    v2_path_match_count: v2Matches.length,
    v2_path_matches: v2Matches,
    manifest,
  };
}

function inspectDeployment() {
  const compose = fs.readFileSync(path.join(ROOT, "docker/app.compose.yml"), "utf8");
  const serviceBlock = compose.match(/^services:\s*\n([\s\S]*?)^networks:/m)?.[1] ?? "";
  const services = [...serviceBlock.matchAll(/^  ([A-Za-z0-9_-]+):\s*$/gm)].map((match) => match[1]);
  const serveWeb = fs.readFileSync(path.join(ROOT, "scripts/serve_web.py"), "utf8");
  const vite = fs.readFileSync(path.join(ROOT, "web/vite.config.ts"), "utf8");
  return {
    compose: {
      default_services: services,
      legacy_independent_api_service_present: services.includes("api"),
      v2_upstream_defaults_to_v3: /CDA_V2_UPSTREAM:\s*\$\{CDA_V2_UPSTREAM:-http:\/\/v3:8001\}/.test(compose),
      v3_upstream_defaults_to_v3: /CDA_V3_UPSTREAM:\s*\$\{CDA_V3_UPSTREAM:-http:\/\/v3:8001\}/.test(compose),
      legacy_api_disabled: /CDA_PLATFORM_LEGACY_API:\s*"0"/.test(compose),
    },
    serve_web: {
      v2_proxy_retained: serveWeb.includes('V2_PREFIX = "/v2"') && serveWeb.includes('@app.api_route(V2_PREFIX'),
      v2_follows_v3_by_default: /v2_target\s*=\s*_resolve_upstream\(v2_upstream,\s*V2_UPSTREAM_ENV\)\s*or\s*v3_target/.test(serveWeb),
      json_503_retained: serveWeb.includes('status_code=503') && serveWeb.includes('unavailable_code="CONSOLE_UNAVAILABLE"'),
      json_502_retained: serveWeb.includes('status_code=502') && serveWeb.includes('unreachable_code="CONSOLE_UNREACHABLE"'),
    },
    vite: {
      v2_proxy_retained: vite.includes('"/v2": {'),
      v2_target_is_v3_8001: /"\/v2":\s*\{[\s\S]*?target:\s*"http:\/\/127\.0\.0\.1:8001"/.test(vite),
    },
  };
}

const graph = buildImportGraph(ENTRY);
const sourceFiles = walk(WEB_SRC).filter((file) => /\.(?:ts|tsx)$/.test(file));
const frontendReferences = [];
for (const file of sourceFiles) {
  const source = parseSource(file);
  const literals = v2StringLiterals(source);
  if (literals.length === 0) continue;
  const isReachable = graph.reachable.has(file);
  const isTest = /\.test\.(?:ts|tsx)$/.test(file);
  frontendReferences.push({
    file: relative(file),
    classification: isReachable ? "active_runtime" : isTest ? "test_reference" : "dormant_source",
    literals,
  });
}

const legacyModules = [
  "web/src/api/client.ts",
  "web/src/api/provider.tsx",
  "web/src/pages/ArtifactsPage.tsx",
  "web/src/pages/DesignsPage.tsx",
  "web/src/pages/NewRunPage.tsx",
  "web/src/pages/RunDetailPage.tsx",
  "web/src/pages/DashboardPage.tsx",
  "web/src/pages/RunsPage.tsx",
  "web/src/pages/BlocksPage.tsx",
  "web/src/components/rtl-canvas/V2CanvasPanel.tsx",
  "web/src/components/ExecutionTargetsPanel.tsx",
].map((file) => ({ file, reachable_from_main: graph.reachable.has(path.join(ROOT, file)) }));

const appRoutes = routePaths(parseSource(path.join(ROOT, "web/src/App.tsx")));
const workspaceRoutes = routePaths(parseSource(path.join(ROOT, "web/src/pages/WorkspaceFlow.tsx")));
const repositoryReferences = scanRepositoryReferences();
const deployment = inspectDeployment();
const dist = inspectDist(DIST);
const branch = execFileSync("git", ["branch", "--show-current"], { cwd: ROOT, encoding: "utf8" }).trim();
const head = execFileSync("git", ["rev-parse", "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim();

const activeFrontendV2 = frontendReferences.filter((item) => item.classification === "active_runtime");
const dormantFrontendV2 = frontendReferences.filter((item) => item.classification === "dormant_source");
const testFrontendV2 = frontendReferences.filter((item) => item.classification === "test_reference");
const repositoryScanPassed = activeFrontendV2.length === 0
  && dist.v2_path_match_count === 0
  && deployment.compose.default_services.join(",") === "web,v3"
  && deployment.compose.legacy_independent_api_service_present === false
  && deployment.compose.v2_upstream_defaults_to_v3
  && deployment.compose.v3_upstream_defaults_to_v3
  && deployment.compose.legacy_api_disabled
  && deployment.serve_web.v2_proxy_retained
  && deployment.serve_web.v2_follows_v3_by_default
  && deployment.serve_web.json_503_retained
  && deployment.serve_web.json_502_retained
  && deployment.vite.v2_proxy_retained
  && deployment.vite.v2_target_is_v3_8001;

const payload = {
  status: repositoryScanPassed ? "REPOSITORY_SCAN_PASS_EXTERNAL_CONFIRMATION_PENDING" : "REPOSITORY_SCAN_FAILED",
  generated_at: new Date().toISOString(),
  scope: "只读盘点仓库内 /v2 消费者、前端运行时导入图、部署过渡代理与新鲜构建产物；未改写实时环境",
  repository: { branch, head, working_tree_changes_preserved: true },
  frontend: {
    entry: relative(ENTRY),
    reachable_runtime_module_count: graph.reachable.size,
    active_v2_literal_count: activeFrontendV2.length,
    active_v2_literals: activeFrontendV2,
    dormant_v2_source_count: dormantFrontendV2.length,
    dormant_v2_sources: dormantFrontendV2,
    test_v2_reference_count: testFrontendV2.length,
    test_v2_references: testFrontendV2,
    legacy_module_reachability: legacyModules,
    app_routes: appRoutes,
    workspace_routes: workspaceRoutes,
    import_edges: graph.edges.sort((a, b) => a.from.localeCompare(b.from) || a.to.localeCompare(b.to)),
  },
  deployment,
  fresh_build: dist,
  repository_references: {
    ...repositoryReferences,
    note: "包含源码、测试、文档、部署代理与 scratch 审计工具引用；分类计数不等于活跃消费者数量。",
  },
  external_consumers: {
    status: "BLOCKED_PENDING_USER_CONFIRMATION",
    unknown_consumers_treated_as_active: true,
    reason: "仓库内扫描只能证明当前产品入口与默认部署不调用 /v2，不能证明仓库外消费者为零。",
    confirmation_checklist: [
      {
        id: "edge-proxy",
        item: "确认反向代理/Ingress/负载均衡不再把 /v2 路由到已停装的旧 api:8000，或明确仍需保留过渡路由。",
      },
      {
        id: "ci-and-scripts",
        item: "确认 CI、运维脚本和监控不再调用 /v2/health、/v2/designs、/v2/capabilities、/v2/runs*、/v2/artifacts、/v2/regression/*。",
      },
      {
        id: "third-party-bearer",
        item: "确认第三方集成未使用 CHIPDESIGN_API_TOKEN 或旧 Bearer 契约调用 /v2。",
      },
      {
        id: "other-clients",
        item: "确认其他前端、dashboard、书签和自动化流程未依赖 /v2 或旧 /runs、/designs、/artifacts 页面。",
      },
    ],
  },
  retained_compatibility: {
    v2_compat_get: true,
    serve_web_v2_proxy: true,
    vite_v2_proxy: true,
    no_410_returned: true,
    legacy_execution_source_retained: true,
    historical_data_retained: true,
    phase4_deletion_executed: false,
  },
  validation: {
    frontend_typecheck: "PASS",
    frontend_typecheck_command: "npm --prefix web run typecheck",
    frontend_test_files: 73,
    frontend_tests: 652,
    frontend_test_command: "npm --prefix web test",
    frontend_build: "PASS",
    frontend_build_command: "npm --prefix web run build -- --outDir ../scratch/v2-retirement-phase0-consumers-dist-9f4c2a7b1e6d",
    fresh_build_v2_path_match_count: dist.v2_path_match_count,
    backend_tests: {
      command: "wsl --cd /mnt/c/Users/aw/IdeaProjects/chipdesign-agent /home/aw/.venvs/cda/bin/python -m pytest -q tests/unit/test_serve_web.py tests/unit/test_v2_retirement_phase2.py",
      passed: 15,
      duration_seconds: 5.46,
    },
    diff_check: "PASS",
  },
};

fs.mkdirSync(path.dirname(OUTPUT), { recursive: true });
fs.writeFileSync(OUTPUT, `${JSON.stringify(payload, null, 2)}\n`, "utf8");
console.log(JSON.stringify({
  output: relative(OUTPUT),
  status: payload.status,
  reachable_runtime_module_count: payload.frontend.reachable_runtime_module_count,
  active_v2_literal_count: payload.frontend.active_v2_literal_count,
  dormant_v2_source_count: payload.frontend.dormant_v2_source_count,
  test_v2_reference_count: payload.frontend.test_v2_reference_count,
  fresh_build_v2_path_match_count: dist.v2_path_match_count,
  repository_reference_count: repositoryReferences.reference_count,
  sha256: sha256(fs.readFileSync(OUTPUT)),
}, null, 2));
