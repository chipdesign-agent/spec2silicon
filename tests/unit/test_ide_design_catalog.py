"""批准模板目录与 IDE 列表分页契约的纯逻辑校验。

真分页、排序、搜索与游标篡改在 ``tests/integration/test_ide_design_api_mysql.py`` 里用 MySQL 验证；
这里只覆盖不依赖数据库的契约边界（模板目录投影、游标密钥与绑定、DTO 上限）。
"""

import base64

import pytest
from pydantic import ValidationError

from app.api.v3.config import IDE_CURSOR_KEY_ENV, MODE_ENV, EnterpriseSettings, _parse_cursor_key
from app.api.v3.ide_contract import CursorBinding, CursorCodec, CursorPosition, Page
from app.api.v3.ide_design_schemas import DesignTemplateParameter, DesignTemplatePort
from app.api.v3.ide_designs import WORKSPACE_DESIGN_TEMPLATES, template_view
from app.design.asset_service import approved_templates, template_logical_path
from app.design.asset_store import DESIGN_LIST_SORTS, DESIGN_LIST_STATUSES, DesignListQuery
from app.design.models import APPROVED_TEMPLATES, AssetDesignCreate, AssetDesignView
from app.errors import ConfigurationError, InvalidRequestError

_KEY = b"k" * 32


def _binding(**overrides):
    values = {
        "scope_key": "t/p/w", "subject": "user:alice", "resource": "t/p/w/designs",
        "filters": {"q": None, "status": "active", "category": None, "tag": None},
        "sort": "created_at:desc",
    }
    values.update(overrides)
    return CursorBinding(**values)


def test_approved_templates_are_the_single_source_of_the_create_contract() -> None:
    assert APPROVED_TEMPLATES == ("fifo", "async_fifo", "apb", "uart", "spi", "axi_lite")
    assert tuple(entry.template for entry in approved_templates()) == APPROVED_TEMPLATES
    for name in APPROVED_TEMPLATES:
        assert AssetDesignCreate(design_key="k", mode="template", template=name).template == name
    with pytest.raises(ValidationError):
        AssetDesignCreate(design_key="k", mode="template", template="not_registered")


def test_template_view_projects_registry_without_repository_layout() -> None:
    for entry in approved_templates():
        view = template_view(entry)
        assert view.template == entry.template and view.top_module == entry.profile.top
        assert view.ports and view.clocks and view.source_files
        assert view.spec_checksum.startswith("sha256:")
        assert view.model_dump(by_alias=True)["schema"] == 1
        # 只给设计内逻辑路径，不泄露 examples/ 仓库布局。
        assert all(not path.startswith("/") and "examples/" not in path for path in view.source_files)
        expected = tuple(template_logical_path(item)
                         for item in (entry.profile.golden_sources or (entry.profile.golden_rtl,)))
        assert view.source_files == expected
        assert {port.name for port in view.ports} >= {clock.clock for clock in view.clocks}


def test_template_logical_path_drops_repository_prefix() -> None:
    assert template_logical_path("examples/fifo/rtl/fifo.sv") == "rtl/fifo.sv"


def test_template_dto_accepts_every_registry_shape_and_stays_bounded() -> None:
    # registry 的 PortContract 允许 inout；窄于注册表会让合法模板变成 500。
    assert DesignTemplatePort(name="pad", direction="inout", width=8).direction == "inout"
    assert DesignTemplateParameter(name="P", value=8).value == 8
    assert DesignTemplateParameter(name="P", value="8'hFF").value == "8'hFF"
    for invalid in (2**31, -(2**31) - 1, "x" * 65, "", True):
        with pytest.raises(ValidationError):
            DesignTemplateParameter(name="P", value=invalid)


def test_template_route_does_not_collide_with_legacy_design_detail() -> None:
    assert WORKSPACE_DESIGN_TEMPLATES.endswith("/design-templates")
    assert "{design_id}" not in WORKSPACE_DESIGN_TEMPLATES


def test_cursor_key_parsing_is_fail_closed() -> None:
    assert IDE_CURSOR_KEY_ENV == "CDA_IDE_CURSOR_KEY"
    assert _parse_cursor_key(None) is None and _parse_cursor_key("   ") is None
    assert _parse_cursor_key("ab" * 32) == bytes.fromhex("ab" * 32)
    assert _parse_cursor_key(base64.b64encode(_KEY).decode()) == _KEY
    for invalid in ("short", base64.b64encode(b"k" * 31).decode(), "not-base64!!"):
        with pytest.raises(ConfigurationError):
            _parse_cursor_key(invalid)


def test_enterprise_settings_reads_cursor_key_without_leaking_it() -> None:
    settings = EnterpriseSettings.from_env({MODE_ENV: "enterprise", IDE_CURSOR_KEY_ENV: "ab" * 32})
    assert settings.ide_cursor_key == bytes.fromhex("ab" * 32)
    assert "abababab" not in repr(settings)
    assert EnterpriseSettings.from_env({MODE_ENV: "enterprise"}).ide_cursor_key is None


def test_cursor_roundtrip_binds_scope_subject_filters_and_sort() -> None:
    codec = CursorCodec(_KEY)
    binding = _binding()
    position = CursorPosition(id="0" * 32, version=3)
    assert codec.decode(codec.encode(position, binding=binding), binding=binding) == position
    for override in ({"scope_key": "t/p/other"}, {"subject": "user:bob"}, {"resource": "t/p/w/runs"},
                     {"sort": "head_seq:desc"}, {"filters": {"q": "fifo"}}):
        with pytest.raises(InvalidRequestError):
            codec.decode(codec.encode(position, binding=binding), binding=_binding(**override))
    token = codec.encode(position, binding=binding)
    with pytest.raises(InvalidRequestError):
        codec.decode(token[:-2] + ("aa" if token[-2:] != "aa" else "bb"), binding=binding)


def test_cursor_requires_exactly_one_order_coordinate() -> None:
    with pytest.raises(ValidationError):
        CursorPosition(id="0" * 32)
    with pytest.raises(ValidationError):
        CursorPosition(id="0" * 32, version=1, created_at="2026-01-01T00:00:00+00:00")


def test_design_list_query_stays_inside_the_store_whitelist() -> None:
    assert DESIGN_LIST_SORTS == ("created_at:desc", "created_at:asc", "head_seq:desc", "head_seq:asc")
    assert DESIGN_LIST_STATUSES == ("active", "archived", "all")
    query = DesignListQuery(query=None, status="active", category=None, tag=None,
                            sort="created_at:desc", limit=50)
    assert query.sort in DESIGN_LIST_SORTS and query.after_id is None


def test_page_contract_rejects_inconsistent_pagination() -> None:
    assert Page[AssetDesignView](items=(), next_cursor=None, has_more=False, count=0).count == 0
    for kwargs in ({"items": (), "next_cursor": "x", "has_more": True},
                   {"items": (), "next_cursor": "x", "has_more": False},
                   {"items": (), "next_cursor": None, "has_more": False, "count": -1}):
        with pytest.raises(ValidationError):
            Page[AssetDesignView](**kwargs)
