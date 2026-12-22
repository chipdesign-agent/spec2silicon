"""局部约束 DSL。仅固定模板能进入 ORFS；执行回执缺失时拒绝成功。"""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.errors import ConflictError


class Operation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False, frozen=True)


class Padding(Operation):
    kind: Literal['padding']
    sites: int = Field(ge=1, le=8)


class Blockage(Operation):
    kind: Literal['blockage']


class Move(Operation):
    kind: Literal['move', 'macro']
    instance: str = Field(pattern=r'^[a-zA-Z0-9_.$/:\[\]-]{1,160}$')
    x_um: float = Field(ge=0, le=1e6)
    y_um: float = Field(ge=0, le=1e6)


Placement = Annotated[Padding | Blockage | Move, Field(discriminator='kind')]


class Constraint(Operation):
    placement: Placement
    bounds: tuple[int, int, int, int]
    units: int = Field(gt=0, le=1000000)

    def destination(self) -> tuple[int, int]:
        op = self.placement
        assert isinstance(op, Move)
        return round(op.x_um * self.units), round(op.y_um * self.units)

    def check_def(self, data: bytes, *, final: bool = False) -> None:
        units = re.search(rb'(?m)^UNITS\s+DISTANCE\s+MICRONS\s+(\d+)', data)
        if not units or int(units[1]) != self.units:
            raise ConflictError('Placement units differ from DEF')
        op = self.placement
        die = re.search(rb'(?m)^DIEAREA\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+\(\s*(-?\d+)\s+(-?\d+)', data)
        if not die:
            raise ConflictError('Rectangular DEF die required')
        x0, y0, x1, y1 = map(int, die.groups())
        lft, bot, rgt, upper = self.bounds
        if not (x0 <= lft < rgt <= x1 and y0 <= bot < upper <= y1):
            raise ConflictError('Selection outside die')
        if final and isinstance(op, Blockage):
            rectangles = re.findall(rb'-\s+PLACEMENT\s+RECT\s+\(\s*(\d+)\s+(\d+)\s*\)\s+\(\s*(\d+)\s+(\d+)\s*\)', data)
            if not any(tuple(map(int, rect)) == self.bounds for rect in rectangles):
                raise ConflictError('Final DEF missing placement blockage')
        if not isinstance(op, Move):
            return
        dx, dy = self.destination()
        if not (x0 <= dx < x1 and y0 <= dy < y1):
            raise ConflictError('Destination outside die')
        if op.kind == 'move' and not final:
            rows = re.findall(rb'(?m)^ROW\s+\S+\s+\S+\s+(\d+)\s+(\d+)\s+\S+\s+DO\s+(\d+)\s+BY\s+1\s+STEP\s+(\d+)', data)
            if not any(dy == y and step and x <= dx < x + count * step and (dx-x) % step == 0
                       for x, y, count, step in (map(int, row) for row in rows)):
                raise ConflictError('Choose a standard-cell row and site origin')
        start = data.find(b'\nCOMPONENTS ')
        end = data.find(b'END COMPONENTS', start)
        component = re.compile(rb'(?m)^\s*-\s+' + re.escape(op.instance.encode()) +
                               rb'\s+[^;]*?\+\s+(PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)')
        match = component.search(data, start, end) if end > start >= 0 else None
        if not match:
            raise ConflictError('Instance not found in DEF')
        x, y = int(match[2]), int(match[3])
        left, bottom, right, top = self.bounds
        if final:
            if match[1] != b'FIXED' or (x, y) != self.destination():
                raise ConflictError('Final DEF did not retain fixed placement')
        elif not (left <= x <= right and bottom <= y <= top) or (x, y) == self.destination():
            raise ConflictError('Select the instance origin and a different destination')

    def hook(self) -> tuple[str, str]:
        op = self.placement
        left, bottom, right, top = self.bounds
        stage = 'POST_FLOORPLAN_TCL'
        script = f'''set b [ord::get_db_block]
set core [$b getCoreArea]
if {{[$b getDbUnitsPerMicron] != {self.units}}} {{ error "DBU mismatch" }}
set n 1
'''
        if isinstance(op, Move):
            x, y = self.destination()
            script += f'''set obj [$b findInst {{{op.instance}}}]
if {{$obj eq "NULL" || $obj eq ""}} {{ error "Instance missing" }}
set master [$obj getMaster]
if {{[$master isBlock] != {int(op.kind == 'macro')}}} {{ error "Instance type mismatch" }}
if {{[$obj isFixed]}} {{ error "Already fixed" }}
$obj setLocation {x} {y}
$obj setPlacementStatus FIRM
set box [$obj getBBox]
if {{[$box xMin] < [$core xMin] || [$box yMin] < [$core yMin] || [$box xMax] > [$core xMax] || [$box yMax] > [$core yMax]}} {{ error "Outside core" }}
'''
        else:
            script += f'''if {{{left} < [$core xMin] || {bottom} < [$core yMin] || {right} > [$core xMax] || {top} > [$core yMax]}} {{ error "Selection outside core" }}
'''
            if isinstance(op, Blockage):
                script += f'''set blockage [odb::dbBlockage_create $b {left} {bottom} {right} {top}]
if {{$blockage eq "NULL" || $blockage eq ""}} {{ error "Blockage failed" }}
'''
            else:
                stage = 'PRE_DETAIL_PLACE_TCL'
                script += f'''set n 0
foreach cell [get_cells -hierarchical *] {{
  set obj [sta::sta_to_db_inst $cell]
  if {{$obj eq "NULL" || $obj eq ""}} {{ continue }}
  if {{[$obj isFixed] || ![$obj isPlaced] || [[$obj getMaster] isBlock]}} {{ continue }}
  lassign [$obj getLocation] x y
  if {{$x >= {left} && $x <= {right} && $y >= {bottom} && $y <= {top}}} {{
    set_placement_padding -instances [list $cell] -left {op.sites} -right {op.sites}
    incr n
  }}
}}
if {{!$n}} {{ error "No movable cells at detail placement" }}
'''
        script += '''set receipt [open [file join $::env(WORK_HOME) placement.count] {WRONLY CREAT EXCL}]
puts $receipt $n
close $receipt
'''
        return stage, script
