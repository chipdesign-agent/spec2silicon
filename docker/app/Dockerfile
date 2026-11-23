# 应用服务镜像：复用已在本机验收的 EDA 工具链镜像，只补 Python 运行依赖。
#
# 构建上下文是仓库根：
#   docker build -f docker/app/Dockerfile -t cda-app:1.0 .
#
# 约束：
# * 基础镜像必须取本机已有镜像（受限网络下 Docker Hub 不可达）；默认 ``cda-eda:6.9``
#   是当前唯一带 pydantic 且通过真实仿真验收的镜像，可用 ``--build-arg BASE_IMAGE=`` 覆盖；
# * 应用代码不打进镜像：部署时用 compose 把仓库按**宿主绝对路径**挂到容器内同一位置，
#   这样 API 内 Docker 沙箱生成的 ``-v <宿主路径>`` 在 daemon 侧仍然有效；
# * 依赖版本完全来自 ``requirements.lock``，不在此文件里写浮动版本。
ARG BASE_IMAGE=cda-eda:6.9
FROM ${BASE_IMAGE}

USER root
COPY requirements.lock /tmp/requirements.lock
RUN /opt/eda/env/bin/python -m pip install --no-cache-dir -r /tmp/requirements.lock \
 && rm -f /tmp/requirements.lock

USER 1000:1000
CMD ["/opt/eda/env/bin/python", "--version"]
