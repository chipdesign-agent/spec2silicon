"""live 端点診断：鍵を使わずに、DNS 解決結果と素の HTTPS 応答だけを見る。

目的は「パス設定の問題」か「egress/IPv6/DNS の問題」かを切り分けること。
"""
from __future__ import annotations

import socket
import ssl
import sys
import urllib.request

HOSTS = {
    "env.qwen": "dashscope.aliyuncs.com",
    "env.qianwen": "maas.qianwenaiapi.com",
}
PATHS = ["/chat/completions", "/compatible-mode/v1/chat/completions", "/v1/models", "/"]


def probe(host: str) -> None:
    print(f"=== {host} ===")
    for fam_name, fam in (("INET", socket.AF_INET), ("INET6", socket.AF_INET6)):
        try:
            rows = socket.getaddrinfo(host, 443, fam, socket.SOCK_STREAM)
            addrs = sorted({r[4][0] for r in rows})
            print(f"  getaddrinfo {fam_name}: {addrs}")
        except OSError as exc:
            print(f"  getaddrinfo {fam_name}: ERR {exc}")
    ctx = ssl.create_default_context()
    for path in PATHS:
        url = f"https://{host}{path}"
        try:
            req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=12, context=ctx) as resp:  # noqa: S310
                body = resp.read(200)
                print(f"  GET {path}: HTTP {resp.status} {body[:120]!r}")
        except urllib.error.HTTPError as exc:
            print(f"  GET {path}: HTTP {exc.code}")
        except Exception as exc:  # noqa: BLE001
            print(f"  GET {path}: {type(exc).__name__}: {exc}")


def main() -> int:
    which = sys.argv[1] if len(sys.argv) > 1 else None
    targets = {which: HOSTS[which]} if which else HOSTS
    for label, host in targets.items():
        print(f"--- {label} -> {host}")
        probe(host)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
