"""KLayout 批处理入口；仅由白名单调用，加载暂存的 DEF、LEF 与真实标准单元 GDS。"""
from __future__ import annotations

import json
from pathlib import Path


def main() -> None:
    import pya

    config = json.loads(Path("streamout.json").read_text("utf-8"))
    options = pya.LoadLayoutOptions()
    options.lefdef_config.read_lef_with_def = False
    options.lefdef_config.lef_files = config["lefs"]
    options.lefdef_config.map_file = "layers.map"
    layout = pya.Layout()
    layout.read("design.def", options)
    top = layout.cell(config["top"])
    if top is None:
        raise RuntimeError("DEF 缺少指定顶层")
    # 仅清空内存中的 LEF 抽象几何；从原始 GDS 载入真实几何，不修改任何 PDK 文件。
    for cell in layout.each_cell():
        if cell.cell_index() != top.cell_index() and not cell.name.startswith("VIA_"):
            cell.clear()
    for source in config["gds"]:
        layout.read(source)
    merged = pya.Layout()
    merged.dbu = layout.dbu
    root = merged.create_cell(config["top"])
    root.copy_tree(layout.cell(config["top"]))
    empty = [cell.name for cell in merged.each_cell() if cell.is_empty()]
    if empty:
        raise RuntimeError("缺少真实 GDS 单元，拒绝导出：" + ",".join(empty))
    if Path("design.gds").exists():
        raise RuntimeError("GDS 输出已存在，拒绝覆盖")
    merged.write("design.gds")
    loaded = pya.Layout()
    loaded.read("design.gds")
    if loaded.cell(config["top"]) is None or any(cell.is_empty() for cell in loaded.each_cell()):
        raise RuntimeError("导出 GDS 回读缺少顶层或包含空单元")
    with Path("report_gds.rpt").open("x", encoding="utf-8") as handle:
        handle.write(f"GDS_TOP {config['top']}\nGDS_CELLS {loaded.cells()}\nSTEP gds COMPLETE\n")


if __name__ == "__main__":
    main()
