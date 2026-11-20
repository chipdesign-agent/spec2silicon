"""CirFix 子集适配（Phase E1）。

模块划分：

* ``manifest``  —— 要适配哪些题、每题端口/需求/缺陷说明，以及跳过清单；
* ``adapt``     —— 生成 ``examples/cirfix_<bench>_<variant>/`` 工程与 ``cases.json``；
* ``validate``  —— 双向验证（缺陷版必须失败、官方修复版必须通过），写 ``validation.json``。
"""
