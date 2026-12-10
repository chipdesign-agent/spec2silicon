#!/usr/bin/env python3
from __future__ import annotations
import re, subprocess
from minio import Minio

BUCKET = "cda-unified-scratch-b5acce550002"
CONTAINER = "cda-uni-minio-b5acce550002"
KEYS = {
    "CHILD": "_unified_evidence/v1/1fc20ba3b855deef606fa03fa112439305008383e2a6a7ec2ae1b3cf3236cc4d/937b445fa8044d1b89a073d95617e955/595fd5671b4d542c9997de3ef46b7870/92a0404dac004034859b5364fc1bf748/1/results/0fa30c6adb0c5e28a03ef12af4315e8c02c44862b566da8ba756f5c329e40608/bytes",
    "PARENT": "_unified_evidence/v1/1fc20ba3b855deef606fa03fa112439305008383e2a6a7ec2ae1b3cf3236cc4d/f9c36224e548410ca5106e58663847c4/f04e770180b15ad1b5941a8fe0a144c2/a6049a144b2d4ba0818a4882f7bdb704/1/results/b8a747b00e3f154d3b77aad4470486c08c769f3427345488390d7ccf275aced1/bytes",
}

def env(n): return subprocess.run(["docker","exec",CONTAINER,"printenv",n],capture_output=True,text=True,check=True).stdout.strip()
def ep():
    o=subprocess.run(["docker","port",CONTAINER,"9000/tcp"],capture_output=True,text=True,check=True).stdout
    m=re.search(r":(\d+)",o); return f"127.0.0.1:{m.group(1)}"

c=Minio(ep(),access_key=env("MINIO_ROOT_USER"),secret_key=env("MINIO_ROOT_PASSWORD"),secure=False)
for label,k in KEYS.items():
    r=c.get_object(BUCKET,k); b=r.read(); r.close(); r.release_conn()
    ts=re.search(rb"<testsuite[^>]*>",b).group(0).decode("utf-8","replace")
    fails=len(re.findall(rb"<failure\b",b)); errs=len(re.findall(rb"<error\b",b))
    print(f"{label}: {ts}")
    print(f"   <failure> count={fails}  <error> count={errs}  <testcase> count={len(re.findall(rb'<testcase\b',b))}")
