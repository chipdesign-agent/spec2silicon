from __future__ import annotations

import json

from app.models.rtl_bundle import BundleTextInput, SourceText
from app.tools.eda.rtl_index import parse_index, render_index_script


def test_index_recipe_uses_bundle_identity_and_hierarchical_sources() -> None:
    bundle = BundleTextInput(
        top="root", entry_file="rtl/top.sv",
        files=(SourceText(path="rtl/top.sv", text="module root; endmodule\n"),
               SourceText(path="inc/types.svh", role="header", text="// header\n")),
        include_dirs=("inc",), parameters={"WIDTH": 8},
    )
    script = render_index_script(bundle)
    assert "read_verilog -sv -I/input/rtl/inc /input/rtl/rtl/top.sv" in script
    assert "hierarchy -check -top root -chparam WIDTH 8" in script
    assert "flatten" not in script


def test_project_source_spans_and_keep_child_port_order() -> None:
    bundle = BundleTextInput(
        top="root", entry_file="rtl/top.sv",
        files=(SourceText(path="rtl/top.sv", text="module root(input [4:7] x);\nendmodule\n"),),
    )
    src = {"src": "/input/rtl/rtl/top.sv:1.19-1.29|/other/path:1.1-1.2|/input/rtl/rtl/top.sv:4.1-4.2"}
    native = {"creator": "Yosys test", "modules": {
        "root": {
            "ports": {"x": {"bits": [2, 3, 4, 5], "direction": "input", "upto": 1, "offset": 4}},
            "netnames": {"x": {"bits": [2, 3, 4, 5], "attributes": src}},
            "cells": {"u": {"type": "child", "connections": {"p": [4, 2]}, "attributes": src}},
        },
        "child": {"ports": {"p": {"bits": [2, 3], "direction": "input"}}},
    }}
    index = parse_index(json.dumps(native).encode(), bundle=bundle,
                        design_id="design", revision_id="rev", snapshot_hash="snapshot")
    port = index.modules["root"].ports["x"]
    assert port.upto and port.offset == 4
    assert [(span.path, span.start_line, span.start_column) for span in port.source] == [("rtl/top.sv", 1, 19)]
    assert index.modules["root"].instances["u"].pins["p"].bits == [4, 2]
    assert index.modules["root"].instances["u"].pins["p"].direction == "input"
