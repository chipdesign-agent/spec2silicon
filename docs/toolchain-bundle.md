# 工具包镜像生产（固定上游发行包）

本轮只交付锁校验、确定性构建上下文与构建入口；**没有下载、没有构建、没有探测**任何真实上游工具，示例锁故意不可用。下面写的版本、摘要与哈希都必须来自将来实际执行，不得照抄本文占位说明。

## 与既有镜像的关系

```text
docker/tools/Dockerfile  + toolchain.lock.json
        │  docker build（scripts/docker_build_tools.sh）
        ▼
cda-eda-tools:<固定版本>  →  /opt/eda-tools/{bin,lib,versions.json}
        │  作为只读源层被引用
        ▼
docker/Dockerfile         →  FROM ${EDA_TOOLS_IMAGE} AS eda_tools
                             COPY --from=eda_tools /opt/eda-tools/ /opt/eda-tools/
                             sha256sum -c（EDA_TOOLS_MANIFEST_SHA256）
```

工具包层只回答"这七个工具是什么版本"；形式、综合、SVG 与后端能否真正跑通，仍以 `app/tools/eda/probe.py` 的显式探测为准（`combination_verified` 固定 false）。构建成功不等于组合可用。

## 唯一构建输入：锁文件

`docker/tools/toolchain.lock.json` 不存在于仓库中，必须由使用者按 `docker/tools/toolchain.lock.example.json` 的结构生成。模型定义在 `app/tools/eda/bundle.py`，`extra="forbid"`，多余字段一律拒绝。

| 字段 | 约束 |
|---|---|
| `schema_version` | 固定 `1`；结构变更升版本，不静默兼容 |
| `platform` | 固定 `linux/amd64` |
| `base_image` | 必须 `name:tag@sha256:<64 hex>`，且不能是 `latest` |
| `packages[]` | 1–128 项，包名唯一 |
| `packages[].kind` | `deb` 或 `tarball` |
| `packages[].url` | 仅 `https://`，字符限于 `A-Za-z0-9._~:/?&=%` 与 `-`，结尾必须是 `.deb` 或 `.tar.gz/.tgz/.tar.xz/.txz` |
| `packages[].sha256` | 64 位小写十六进制，且不能是全零占位 |
| `packages[].strip_components` | 0–3；`kind=deb` 必须为 0 |
| `provides` | 键必须恰好是七项工具；值是提供它的已登记包名，不得为空或重复 |
| `versions` | 键必须恰好是七项工具；值为该工具版本命令的真实输出，会拒绝空值、首尾空白、控制字符与 `latest/unknown/n/a/none/tbd` |

`kind` 与地址后缀必须一致：`deb` 只能指向 `.deb`，`tarball` 不能指向 `.deb`；不支持的扩展名在结构校验阶段就失败，不会等到容器里解包才暴露。落盘文件名由 `name`/`version` 生成（见 `ToolPackage.filename`），不沿用远端文件名，避免 `?download=1` 之类的地址把文件名带歪。

### 示例锁为什么不能直接用

`toolchain.lock.example.json` 的 `base_image` 与全部 `sha256` 都是 64 个 `0`，`versions` 是 `<真实 ... 输出>` 文本。`bundle check` 会以"不能是全零占位"和"结构校验未通过"拒绝它。这是刻意设计：仓库里不存在一份"看起来能用"的假锁。

## 生成的构建上下文

`prepare` 子命令把锁机械翻译成四个文件，全部由代码生成，锁文件不能注入命令：

```bash
python -m app.tools.eda.bundle check   --lock docker/tools/toolchain.lock.json
python -m app.tools.eda.bundle prepare --lock docker/tools/toolchain.lock.json \
  --out scratch/toolchain-build/<tag>
python -m app.tools.eda.bundle verify  --lock docker/tools/toolchain.lock.json \
  --versions 容器导出的 versions.json
```

- `install.sh`：`set -eu`；逐包 `curl -fsSL --retry 3 --retry-all-errors` → `sha256sum -c -` → `dpkg -i` 或 `tar -xJf/-xzf --strip-components=N -C /opt/eda-tools`。摘要不符即失败，没有"先装上再说"的分支。
- `probe_versions.py`：命令表固定为 `yosys -V`、`sby --version`、`z3 --version`、`yosys -V`（slang 条目）、`openroad -version`、`klayout -v`、`node -p require("netlistsvg/package.json").version`；每条带 60 秒超时，任何非零退出或空输出打印 `INFRA_FAULT` 并返回 1。sv-elab（原 yosys-slang）自 Yosys v0.67 起静态内置，镜像内没有独立的 `slang` 可执行文件也没有 `slang.so`（2026-12-13 在 `cda-eda:formal` 内实测），因此 slang 的版本身份只能记 yosys 构建行；前端是否真的可用由额外的能力探测 `yosys -Q -T -p "help read_slang"` 单独判定（退出码须为 0、输出须含 `read_slang` 且不含 `No such command`），该帮助文本有 448 行，不写进 versions.json。
- `versions.expected.json` 与 `manifest.sha256`：由锁里的 `versions` 按规范化规则生成——UTF-8、`sort_keys`、紧凑分隔符 `(",", ":")`、非 ASCII 原样保留、末尾恰好一个换行。容器内 `probe_versions.py` 用同一规则写文件，所以两侧可以字节比较。

`docker/tools/Dockerfile` 在构建期执行 `probe_versions.py` 后立刻 `cmp versions.json versions.expected.json`。版本漂移、装错包、少了插件都会让构建失败，而不是留下一个"版本写着 A、实际是 B"的镜像。

`prepare` 可重复执行：内容相同则复用；内容不同抛 `ARTIFACT_INTEGRITY_ERROR` 并拒绝覆盖。上下文目录不自动清理，日志与产物留在原地供复核。

## 三步构建

1. **取得上游包**（仓库外完成）：与基础镜像同一 Linux/amd64 基线、ABI 兼容；`bin/` 需包含七项工具及子进程依赖（`yosys-smtbmc`、ABC、可载入的 slang 插件），`lib/node_modules/netlistsvg` 需自带全部 Node 依赖。每个包记下真实 sha256。
2. **写锁**：复制示例并逐项替换 `base_image`、`packages[]`、`versions`。`versions` 必须是真实输出，不能写标签或"应该差不多"的版本号。
3. **构建**：

```bash
EDA_TOOLS_LOCK=docker/tools/toolchain.lock.json \
  scripts/docker_build_tools.sh cda-eda-tools:<固定版本>
```

脚本行为：显式 tag 必填、拒绝 `latest` 与已存在 tag（不改写历史镜像）；`docker info` 不可达或磁盘余量低于 `MIN_FREE_GIB`（默认 2 GiB）按 `INFRA_FAULT` 退出 69；`prepare` 失败按用法错误退出 2；构建后以 `--network=none` 运行 `cat /opt/eda-tools/versions.json` 并用 `bundle verify` 复核，最后打印 `IMAGE_ID`、`RepoDigests`、清单哈希与两个待填变量。

## 得到两个输入值

- `EDA_TOOLS_MANIFEST_SHA256`：脚本打印的版本清单哈希，与锁里的 `versions` 一一对应。
- `EDA_TOOLS_IMAGE`：`<仓库名>:<固定版本>@sha256:<远端 manifest 摘要>`。摘要必须来自 `RepoDigests`（先按发布流程推送到仓库）；**`IMAGE_ID` 是本地 config digest，不能冒充 manifest 摘要**，没有远端摘要时不得手填。

拿到两个值后再调用 `scripts/docker_build.sh <新标签>`；那边会再次校验 `EDA_TOOLS_IMAGE` 的形状、`EDA_TOOLS_MANIFEST_SHA256` 的 64 hex，并在镜像内 `sha256sum -c` 复核。

## 边界与未做项

- 不校验供应链真实性：没有签名验证、SBOM、CVE 扫描，也没有复现上游构建；只保证"下载到的字节就是锁里那串 sha256"。
- 不保证 `dpkg -i` 的依赖能被满足：deb 只装包本身不带依赖解析，缺运行库会在构建期 `probe_versions.py` 失败，或在运行期表现为 NOT_INSTALLED。
- 不自动回填 digest、不改 `docker/Dockerfile` 默认值、不清理 `scratch/toolchain-build/`。
- 待执行验证（授权后实测并写入 `COMPAT.md`）：dpkg 依赖顺序、tarball/`node_modules` 实际布局与 `strip_components` 取值、`cmp` 对换行的严格性、`docker run --network=none cat` 可用性、WSL 9p 上 `df -Pk` 的输出格式。
