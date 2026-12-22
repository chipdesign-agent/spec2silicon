# 不使用 ``# syntax=docker/dockerfile:1``：本文件只用 BuildKit 内置前端就支持的指令，
# 而 Phase 6.8 实测 Docker Hub（registry-1.docker.io）不可达时，该行会让构建在
# “resolve image config for docker-image://docker/dockerfile:1” 阶段直接失败。
# 去掉它不降低任何校验，反而少一个会随 tag 漂移的外部依赖。
#
# ChipDesign Agent 沙箱镜像（Phase 6.6 起草，Phase 6.7 真实构建，Phase 6.8 供应链修复）：可复现构建。
#
# 构建入口是 ``scripts/docker_build.sh``，不要直接 ``docker build``：
#   * 基础镜像必须带 digest（``ubuntu:24.04@sha256:<64 hex>``），脚本会校验并拒绝裸 tag，
#     避免"同名 tag 被替换"导致镜像内容漂移；
#   * micromamba 可执行文件必须提供 sha256（``MAMBA_SHA256``），脚本会校验。
#     默认值取自官方发布页（2026-11-16）：
#       https://github.com/mamba-org/micromamba-releases/releases/tag/2.9.0-0
#       https://github.com/mamba-org/micromamba-releases/releases/download/2.9.0-0/micromamba-linux-64.sha256
#     Phase 6.7 实测：该 release 资产 ``micromamba-linux-64`` 是**裸静态二进制**（ELF 7f 45 4c 46，
#     18,292,808 B），不是 .tar.bz2；而 ``https://micro.mamba.pm/api/micromamba/linux-64/2.9.0-0``
#     对固定版本返回 404。因此这里直取固定 tag 的 release 资产，不做 tar 解包。
#
# 工具链固定版本与 COMPAT.md 一致（宿主实测可用）：Verilator 5.050、Python 3.12.16、
# cocotb 2.1.0、GNU Make（conda-forge）。刻意**不**安装 neo4j 等无关软件。
ARG BASE_IMAGE
# 后端工具包必须为显式版本 + digest；布局/版本清单契约见 backend-demo.md。
ARG EDA_TOOLS_IMAGE
# 可单独构建的 FIFO 冻结验证层。基础镜像由离线构建和部署明确批准。
ARG FROZEN_BASE_IMAGE=scratch
FROM ${FROZEN_BASE_IMAGE} AS frozen-fifo
WORKDIR /src
COPY app/__init__.py app/errors.py /src/app/
COPY app/models/*.py /src/app/models/
COPY app/models/reference/fifo_model.py /src/app/models/reference/
COPY app/observability/__init__.py app/observability/logging.py /src/app/observability/
COPY app/runtime/__init__.py app/runtime/process.py app/runtime/whitelist.py app/runtime/workspace.py /src/app/runtime/
COPY app/security/redaction.py /src/app/security/
COPY app/storage/__init__.py app/storage/artifact_store.py /src/app/storage/
COPY app/tools/__init__.py /src/app/tools/
COPY app/tools/eda/__init__.py app/tools/eda/base.py app/tools/eda/build.py app/tools/eda/cocotb_runner.py app/tools/eda/failure_window.py app/tools/eda/job_simulation.py /src/app/tools/eda/
COPY app/tools/eda/profiles.py app/tools/eda/registry.py app/tools/eda/results_xml.py app/tools/eda/rtl_bundle.py app/tools/eda/simulation.mk app/tools/eda/tool_trace.py app/tools/eda/verilator.py /src/app/tools/eda/
COPY app/verification/packages/catalog.py app/verification/packages/formal.py /src/app/verification/packages/
COPY app/workflow/__init__.py /src/app/workflow/
COPY app/workflow/v2/__init__.py app/workflow/v2/contracts.py app/workflow/v2/registry.py /src/app/workflow/v2/
COPY examples/fifo/spec.yaml examples/fifo/Makefile /src/examples/fifo/
COPY examples/fifo/verification/fifo_test.py /src/examples/fifo/verification/
RUN --network=none python -B -c 'from os import environ; from pathlib import Path; from tempfile import TemporaryDirectory; from app.runtime.process import ProcessExecutor; from app.tools.eda.job_simulation import FrozenFifoInputs; print(FrozenFifoInputs.from_image(Path("/src")).model_dump_json()); scratch=TemporaryDirectory(); environ["CDA_WORK_DIR"]=scratch.name; workspace=Path(scratch.name)/"probe"; workspace.mkdir(); assert ProcessExecutor().for_workspace(workspace).cwd == workspace; scratch.cleanup()'

FROM ${EDA_TOOLS_IMAGE} AS eda_tools
FROM ${BASE_IMAGE}

ARG DEBIAN_FRONTEND=noninteractive
ARG VERILATOR_VERSION=5.050
ARG PYTHON_VERSION=3.12.16
ARG COCOTB_VERSION=2.1.0
# Phase 6.8：pip 必须钉版本。Scout 在 6.7 上报的 6 个 High（msgpack 1.1.2 ×3、urllib3 2.7.0 ×2）
# 全部来自 conda-forge python 自带的 **pip vendored 副本**（`pip/_vendor/vendor.txt`），
# 不是独立安装的包（镜像里 `import msgpack` / `import urllib3` 均 ModuleNotFoundError）。
# 实测：pip 26.2.2 → vendor msgpack 1.1.2 / urllib3 2.7.0；pip 26.3 → 1.2.4 / 2.8.0（均已修复）。
# pip 26.3 的 vendor.txt 里 setuptools 仍是 70.3.0（上游未更新），这一条无法靠升级 pip 修掉，
# 处置见 PROGRESS.md Phase 6.8（显式接受 + 不可达论证）。
ARG PIP_VERSION=26.3
# CONDA_CHANNEL：默认官方 ``conda-forge``。Phase 6.8 实测受限网络下官方源单包反复
# `(18) Transferred a partial file`（同一包重试 >50 min 未完），因此允许传镜像站 URL；
# 包完整性仍由 conda 的 repodata sha256 校验。
ARG CONDA_CHANNEL=conda-forge
ARG MAMBA_VERSION=2.9.0-0
ARG MAMBA_SHA256
# MAMBA_URL：默认由 scripts/docker_build.sh 传入官方发布地址。Phase 6.8 实测
# GitHub release 资产在受限网络下只有 ~41 KB/s（18 MB 必超时，curl 报 `(18) Transferred a
# partial file`），因此允许用代理源覆盖；**sha256 校验不变**，内容一致才可能通过。
ARG MAMBA_URL

USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl bzip2 \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*

# conda-forge 的 Verilator 依赖自带的 x86_64-conda-linux-gnu-g++，不需要系统 g++
RUN set -eux; \
    curl -fsSL --retry 5 --retry-all-errors --retry-delay 2 -o /tmp/micromamba "${MAMBA_URL}"; \
    echo "${MAMBA_SHA256}  /tmp/micromamba" | sha256sum -c -; \
    mkdir -p /opt/eda/bin; \
    install -m 0755 /tmp/micromamba /opt/eda/bin/micromamba; \
    rm -f /tmp/micromamba; \
    /opt/eda/bin/micromamba --version

ENV MAMBA_ROOT_PREFIX=/opt/eda/root

# 宿主 Phase 2 的同类处置（BLOCKERS.md BLOCKER-001）：默认 30s 读超时对 conda-forge
# 大包/慢链必然失败，放宽到 300s + 10 次重试。只影响超时，不取消任何校验。
RUN printf 'remote_read_timeout_secs: 300\nremote_max_retries: 10\n' > /root/.mambarc

RUN /opt/eda/bin/micromamba create -y -p /opt/eda/env -c "${CONDA_CHANNEL}" \
      "verilator=${VERILATOR_VERSION}" \
      "python=${PYTHON_VERSION}" \
      make \
 && /opt/eda/bin/micromamba clean -a -y

# BLOCKER-006：conda-forge 工具链只提供 triplet 前缀的编译器，而 verilator 生成的
# makefile 与 cocotb 默认找 g++/gcc。这里补上别名；运行侧仍有 triplet 回退，
# 因此已构建的镜像不依赖重建也能工作。
RUN set -eux; \
    ln -sf /opt/eda/env/bin/x86_64-conda-linux-gnu-g++ /opt/eda/env/bin/g++; \
    ln -sf /opt/eda/env/bin/x86_64-conda-linux-gnu-gcc /opt/eda/env/bin/gcc; \
    g++ --version; \
    gcc --version

# 先升级 pip（同时换掉它的 vendored msgpack/urllib3），再装 cocotb；分两层保留缓存粒度。
RUN /opt/eda/env/bin/python -m pip install --no-cache-dir --upgrade "pip==${PIP_VERSION}" \
 && /opt/eda/env/bin/python -m pip --version

RUN /opt/eda/env/bin/python -m pip install --no-cache-dir "cocotb==${COCOTB_VERSION}" \
    "pydantic==2.14.3" "pydantic-core==2.50.4" "annotated-types==0.8.0" \
    "typing-extensions==4.16.0" "typing-inspection==0.4.5" "PyYAML==6.0.3"

# 整个工具包及传递依赖由源镜像 digest 锁定；缺包不能靠浮动 apt/pip 临时补齐。
COPY --from=eda_tools /opt/eda-tools/ /opt/eda-tools/
ARG EDA_TOOLS_MANIFEST_SHA256
RUN test -n "${EDA_TOOLS_MANIFEST_SHA256}" \
 && echo "${EDA_TOOLS_MANIFEST_SHA256}  /opt/eda-tools/versions.json" | sha256sum -c -

# 非 root：运行时宿主还会用 ``--user=$(id -u):$(id -g)`` 覆盖，这里保证镜像内有
# uid 1000 的账户（C-4 断言容器内 UID=1000）。
# ubuntu:24.04 已自带 uid 1000 的 ``ubuntu`` 账户（Phase 6.7 实测：直接 useradd
# --uid 1000 会报 “UID 1000 is not unique”），因此这里幂等复用，只改它的 home。
#
# 家目录固定为 /home/aw，且**由 root 拥有、0755、uid 1000 不可写**：
#   * 这是 Phase 6.5 已验证（C-2/C-3 断言即按此布局写的）的沙箱布局——容器的 $HOME
#     不与宿主 /home/aw 同源，容器里也没有可写的第二个家目录；
#   * 基础镜像自带的 /home/ubuntu 是 uid 1000 可写的空目录，若保留则 ``$HOME`` 指向它就
#     变成“容器内可写家目录”，因此删掉。
# 断言不改（红线），改的是镜像布局。
# H1：账户目录改由构建参数决定，不依赖宿主用户名。
ARG EDA_HOME=/home/cda
RUN set -eux; \
    case "$EDA_HOME" in /home/*) ;; *) exit 2 ;; esac; \
    uid_name="$(getent passwd 1000 | cut -d: -f1)"; \
    if [ -z "$uid_name" ]; then \
      uid_name=eda; \
      useradd --uid 1000 --home-dir "$EDA_HOME" --no-create-home --shell /bin/bash "$uid_name"; \
    fi; \
    usermod --home "$EDA_HOME" --shell /bin/bash "$uid_name"; \
    rm -rf /home/ubuntu; \
    install -d -m 0755 -o 0 -g 0 "$EDA_HOME"; \
    install -d -o 1000 -g 1000 /work; \
    getent passwd 1000; \
    ls -ld /home "$EDA_HOME" /work

ENV PATH=/opt/eda-tools/bin:/opt/eda/env/bin:/opt/eda/bin:$PATH
ENV LD_LIBRARY_PATH=/opt/eda-tools/lib
ENV NODE_PATH=/opt/eda-tools/lib/node_modules
# 这里只核对固定版本输出，不运行综合/形式/后端任务，不声称 PDK 组合可用。
# slang 自 Yosys v0.67 起内置，没有独立可执行文件：版本身份记 yosys 构建行，
# 前端可用性由 help read_slang 单独卡（与 app/tools/eda/bundle.py 的表同源）。
RUN /opt/eda/env/bin/python -c 'import json,subprocess; from pathlib import Path; expected=json.loads(Path("/opt/eda-tools/versions.json").read_text()); commands={"yosys":["yosys","-V"],"sby":["sby","--version"],"z3":["z3","--version"],"slang":["yosys","-V"],"openroad":["openroad","-version"],"klayout":["klayout","-v"],"netlistsvg":["node","-p","require(\"netlistsvg/package.json\").version"]}; results={name:subprocess.run(argv,capture_output=True,text=True,check=True,timeout=60) for name,argv in commands.items()}; cap=subprocess.run(["yosys","-Q","-T","-p","help read_slang"],capture_output=True,text=True,timeout=60); cap_text=cap.stdout+cap.stderr; cap_ok=cap.returncode==0 and "read_slang" in cap_text and "No such command" not in cap_text; valid=all(isinstance(expected.get(name),str) and expected[name].strip() and (result.stdout+result.stderr).strip()==expected[name].strip() for name,result in results.items()) and cap_ok; print(json.dumps({name:(r.stdout+r.stderr).strip() for name,r in results.items()})); raise SystemExit(0 if valid else 2)'
# HOME 必须与 passwd 里的 home 一致，指向 root 拥有的 /home/aw（见上面的说明）
ENV HOME=${EDA_HOME}
USER 1000:1000
WORKDIR /work

CMD ["/bin/bash"]
