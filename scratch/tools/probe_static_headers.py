"""只读探测：Starlette StaticFiles 的 headers 参数与 file_response 行为。

用于 TD-02（/assets/* 缺 cache-control）定性，不修改任何产品代码。
"""

from __future__ import annotations

import inspect

import starlette
from starlette.staticfiles import StaticFiles

print("starlette", starlette.__version__)
print("init signature:", inspect.signature(StaticFiles.__init__))
print("has get_response:", hasattr(StaticFiles, "get_response"))
print("---- __init__ source ----")
print(inspect.getsource(StaticFiles.__init__))
print("---- file_response source ----")
print(inspect.getsource(StaticFiles.file_response))
print("---- get_response source ----")
print(inspect.getsource(StaticFiles.get_response))
