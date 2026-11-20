# 工具包镜像：把固定上游 Linux 发行包装成 ``/opt/eda-tools`` 只读源层。
#
# 构建入口是 ``scripts/docker_build_tools.sh``，不要直接 ``docker build``：
#   * ``BASE_IMAGE`` 来自锁文件里的 ``name:tag@sha256:<64 hex>``，脚本会校验；
#   * ``install.sh`` / ``probe_versions.py`` / ``versions.expected.json`` 由
#     ``app/tools/eda/bundle.py`` 从锁文件机械生成，不含任何手写命令；
#   * 每个包下载后先 ``sha256sum -c``，摘要不符立即失败；
#   * ``versions.json`` 必须与期望文件逐字节相同，否则构建失败——版本漂移不
#     会被"看起来能跑"掩盖。
#
# 不使用 ``# syntax=docker/dockerfile:1``：与 ``docker/Dockerfile`` 同因，
# 该行会在 registry 不可达时让构建卡在拉取前端镜像。
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

# 只装构建期需要的最小工具；工具本体全部来自锁定的上游包。
USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl xz-utils python3 \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/*

COPY install.sh /tmp/toolchain/install.sh
COPY probe_versions.py /tmp/toolchain/probe_versions.py
COPY versions.expected.json /tmp/toolchain/versions.expected.json
RUN sh /tmp/toolchain/install.sh

# 探测真实版本并与锁定期望逐字节比对；任何缺失或漂移都在构建期失败。
RUN /usr/bin/python3 /tmp/toolchain/probe_versions.py \
 && cmp /opt/eda-tools/versions.json /tmp/toolchain/versions.expected.json \
 && sha256sum /opt/eda-tools/versions.json

# 该镜像只作为只读源层被 COPY；仍让目录对非 root 可读，便于人工排查。
RUN install -d -m 0755 /opt/eda-tools/bin /opt/eda-tools/lib \
 && chmod -R a+rX /opt/eda-tools \
 && rm -rf /tmp/toolchain/pkg

ENV PATH=/opt/eda-tools/bin:/usr/local/bin:/usr/bin:/bin
ENV LD_LIBRARY_PATH=/opt/eda-tools/lib

CMD ["/bin/sh"]
