"""多文件接口校验包装器；冻结的单文件补丁与 E1.7 解析器保持不变。"""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace

from app.agent.patches import (
    ModuleInterface,
    PatchRejected,
    contract_from_spec,
    extract_interface,
    resolve_width_bits,
)
from app.errors import DesignGenerationError, UnsupportedToolError
from app.models.rtl_bundle import BundleTextInput, RTLBundle
from app.models.specification import DesignSpec

_MASK = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?\*/')
_MODULE = re.compile(r'\b(module\s+([A-Za-z_][A-Za-z0-9_]*)|endmodule)\b')


def _module_inventory(
    texts: Mapping[str, str], bundle: RTLBundle | BundleTextInput
) -> tuple[dict[str, ModuleInterface], dict[str, str]]:
    """只接受可明确分离的模块声明；宏生成/嵌套或重复身份明确拒绝。"""
    interfaces: dict[str, ModuleInterface] = {}
    owners: dict[str, str] = {}
    for item in bundle.files:
        if item.role != "source":
            continue
        source = texts[item.path]
        clean = _MASK.sub(lambda match: "".join("\n" if c == "\n" else " "
                                                for c in match.group()), source)
        opened: re.Match[str] | None = None
        for token in _MODULE.finditer(clean):
            if token.group(2) is not None:
                if opened is not None:
                    raise UnsupportedToolError("不支持嵌套模块接口", file=item.path)
                opened = token
                continue
            if opened is None:
                raise DesignGenerationError("工程存在未匹配的endmodule", file=item.path)
            name = opened.group(2)
            if name in interfaces:
                raise DesignGenerationError("工程模块身份重复", module=name)
            fragment = source[opened.start():token.end()]
            header = fragment.split(";", 1)[0]
            if "`" in header or "::" in header:
                raise UnsupportedToolError("当前接口适配器不支持宏或package类型端口", module=name)
            try:
                interface = extract_interface(fragment)
            except PatchRejected as exc:
                raise DesignGenerationError("模块接口不可校验", module=name,
                                            rejection=exc.code, detail=exc.message) from exc
            if len(interface.ports) != len({port.name for port in interface.ports}):
                raise DesignGenerationError("模块端口名称重复", module=name)
            if len(interface.parameters) != len({key for key, _ in interface.parameters}):
                raise DesignGenerationError("模块参数名称重复", module=name)
            interfaces[name] = interface
            owners[name] = item.path
            opened = None
        if opened is not None:
            raise DesignGenerationError("工程模块缺少endmodule", file=item.path)
    if bundle.top not in interfaces:
        raise UnsupportedToolError("未找到可校验的顶层模块；不支持宏生成的模块身份", top=bundle.top)
    return interfaces, owners


def module_interfaces(texts: Mapping[str, str], bundle: RTLBundle | BundleTextInput) -> dict[str, ModuleInterface]:
    """完整工程中全部可校验模块的接口库存。"""
    return _module_inventory(texts, bundle)[0]


def module_owners(texts: Mapping[str, str], bundle: RTLBundle | BundleTextInput) -> dict[str, str]:
    """采用相同解析及拒绝规则绑定模块与逻辑 source 路径。"""
    return _module_inventory(texts, bundle)[1]


def check_bundle_interface(texts: Mapping[str, str], bundle: RTLBundle | BundleTextInput, spec: DesignSpec) -> None:
    if bundle.top != spec.design or bundle.parameters != spec.parameters:
        raise DesignGenerationError("工程top或有效参数与规格不一致")
    interface = module_interfaces(texts, bundle)[bundle.top]
    if set(dict(interface.parameters)) != set(bundle.parameters):
        raise DesignGenerationError("顶层参数集合与登记规格不一致")
    if any(not raw.isdigit() for _, raw in interface.parameters):
        raise UnsupportedToolError("当前接口适配器只支持顶层整数参数默认值")
    effective = replace(interface, parameters=tuple((key, str(value))
                                                    for key, value in sorted(bundle.parameters.items())))
    values = dict(effective.parameters)
    for port in effective.ports:
        if resolve_width_bits(port.width, values) is None:
            raise UnsupportedToolError("无法确定顶层有效端口位宽", port=port.name)
    try:
        contract_from_spec(spec).check(effective, require_design_name=True)
    except PatchRejected as exc:
        raise DesignGenerationError("工程有效接口与规格不一致", rejection=exc.code,
                                    detail=exc.message) from exc
