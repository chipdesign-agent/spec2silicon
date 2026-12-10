#!/usr/bin/env python3
"""Recompute child & parent results.xml sha256 straight from the one-time MinIO
using the app's own storage client, comparing to the manifest-pinned checksums.
Reads credentials from the running container env at runtime; prints nothing secret."""
from __future__ import annotations

import hashlib
import re
import subprocess
import sys

BUCKET = "cda-unified-scratch-b5acce550002"
PREFIX = "_unified_evidence/v1/1fc20ba3b855deef606fa03fa112439305008383e2a6a7ec2ae1b3cf3236cc4d"
CHILD_KEY = f"{PREFIX}/937b445fa8044d1b89a073d95617e955/595fd5671b4d542c9997de3ef46b7870/92a0404dac004034859b5364fc1bf748/1/results/0fa30c6adb0c5e28a03ef12af4315e8c02c44862b566da8ba756f5c329e40608/bytes"
PARENT_KEY = f"{PREFIX}/f9c36224e548410ca5106e58663847c4/f04e770180b15ad1b5941a8fe0a144c2/a6049a144b2d4ba0818a4882f7bdb704/1/results/b8a747b00e3f154d3b77aad4470486c08c769f3427345488390d7ccf275aced1/bytes"
CHILD_PIN = "0fa30c6adb0c5e28a03ef12af4315e8c02c44862b566da8ba756f5c329e40608"
PARENT_PIN = "b8a747b00e3f154d3b77aad4470486c08c769f3427345488390d7ccf275aced1"
CONTAINER = "cda-uni-minio-b5acce550002"


def _printenv(name: str) -> str:
    return subprocess.run(["docker", "exec", CONTAINER, "printenv", name],
                          capture_output=True, text=True, check=True).stdout.strip()


def _endpoint() -> str:
    out = subprocess.run(["docker", "port", CONTAINER, "9000/tcp"],
                         capture_output=True, text=True, check=True).stdout
    m = re.search(r"0.0.0.0:(\d+)", out) or re.search(r":(\d+)", out)
    if not m:
        raise SystemExit(f"no mapped port in: {out!r}")
    return f"127.0.0.1:{m.group(1)}"


def main() -> int:
    try:
        from minio import Minio
    except ImportError:
        print("minio package not available in venv")
        return 2
    client = Minio(_endpoint(), access_key=_printenv("MINIO_ROOT_USER"),
                   secret_key=_printenv("MINIO_ROOT_PASSWORD"), secure=False)
    ok = True
    for label, key, pin in (("CHILD", CHILD_KEY, CHILD_PIN), ("PARENT", PARENT_KEY, PARENT_PIN)):
        try:
            resp = client.get_object(BUCKET, key)
            body = resp.read()
            resp.close()
            resp.release_conn()
        except Exception as exc:  # noqa: BLE001
            print(f"{label}: GET FAILED {exc.__class__.__name__}: {exc}")
            ok = False
            continue
        digest = hashlib.sha256(body).hexdigest()
        m = re.search(rb'tests="(\d+)"\s+failures="(\d+)"\s+errors="(\d+)"', body)
        c = m.groups() if m else (b"?", b"?", b"?")
        match = "MATCH" if digest == pin else "MISMATCH"
        ok = ok and digest == pin
        print(f"{label}: bytes={len(body)} sha256={digest} pin={pin} -> {match} tests={c[0].decode()} failures={c[1].decode()} errors={c[2].decode()}")
    print("RESULT", "ALL_MATCH" if ok else "PROBLEM")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
