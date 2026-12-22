"""仅在只读 ORFS 镜像内枚举可用的硬宏库组合。"""
from pathlib import Path
import re

root = Path('/OpenROAD-flow-scripts/flow')
design = root / 'designs/sky130hd/microwatt'
print((design / 'config.mk').read_text()[:2800])
for platform in ('sky130hd',):
    for base in (root / 'platforms' / platform, root / 'designs' / platform):
        for lef in list(base.rglob('*.lef')):
            text = lef.read_text(errors='replace')
            if lef.stem != 'multiply_add_64x64':
                continue
            name = lef.stem
            lib = next(base.rglob(name+'*.lib'), None)
            gds = next(base.rglob(name+'*.gds*'), None)
            print(lef, lib, gds, re.findall(r'SIZE\s+\S+ BY \S+', text)[:1])
            if lib and gds:
                from collections import Counter
                print(Counter(re.findall(r'^\s*PIN\s+(\w+)', text, re.M)))