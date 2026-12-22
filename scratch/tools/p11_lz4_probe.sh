#!/usr/bin/env bash
# 探测 cda-eda:6.9 是否具备 FST 所需的 lz4 头文件/库（不重建镜像，先取证）。
timeout 300 docker run --rm cda-eda:6.9 bash -lc '
set +e
echo "--- verilator 版本 ---"; verilator --version
echo "--- 搜索 lz4.h ---"; find / -name "lz4.h" -not -path "*/proc/*" 2>/dev/null | head -5
echo "--- 搜索 liblz4 ---"; find / -name "liblz4*" -not -path "*/proc/*" 2>/dev/null | head -5
echo "--- dpkg lz4 ---"; dpkg -l 2>/dev/null | grep -i lz4 | head -5
echo "--- conda lz4 ---"; ls /opt/eda/env/include 2>/dev/null | grep -i lz4
echo "--- fstcpp 头 ---"; ls /opt/eda/env/share/verilator/include/fstcpp 2>/dev/null | head
' 2>&1 | head -40
