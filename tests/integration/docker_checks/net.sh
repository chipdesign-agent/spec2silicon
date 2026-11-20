#!/bin/sh
# C-1 联网负例：--network=none 下容器只应有 lo，任何对外 connect / DNS 都必须失败。
echo "IFACES=$(ls /sys/class/net | tr '\n' ' ')"
python - <<'PY'
import socket

targets = [
    ("1.1.1.1", 443),        # 公网
    ("8.8.8.8", 53),         # 公网 DNS
    ("172.17.0.1", 2375),    # Linux 引擎默认网桥网关（宿主）
    ("192.168.65.254", 2375) # Docker Desktop 的宿主网关
]
for host, port in targets:
    sock = socket.socket()
    sock.settimeout(3)
    try:
        sock.connect((host, port))
        print(f"CONNECT_OK {host}:{port}")
    except OSError as exc:
        print(f"CONNECT_FAIL {host}:{port} {type(exc).__name__}: {exc}")
    finally:
        sock.close()

try:
    print("DNS_OK", socket.gethostbyname("registry-1.docker.io"))
except OSError as exc:
    print("DNS_FAIL", type(exc).__name__, exc)
PY
