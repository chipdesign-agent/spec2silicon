"""使用独立小计数器检查镜像内 ORFS hook，不提交用户运行。"""
from pathlib import Path
import sys
from app.runtime.isolation import eda_executor
from app.storage.artifact_store import ArtifactStore
from app.tools.eda.orfs import OrfsRunner
from app.tools.eda.placement import Constraint

if __name__ == '__main__':
    executor, _ = eda_executor(trusted=False)
    store = ArtifactStore(Path('scratch/placement-probes').resolve())
    op = {'kind': sys.argv[1]}
    if op['kind'] == 'padding':
        op['sites'] = 1
    if op['kind'] == 'move':
        op.update(instance=sys.argv[2], x_um=float(sys.argv[3]), y_um=float(sys.argv[4]))
    rtl = b'module probe(input clk, output reg [15:0] q); always @(posedge clk) q<=q+1; endmodule'
    if op['kind'] == 'macro':
        rtl = b'''module probe(input clk, input rst, input [63:0] a,b, output reg [127:0] q);
        wire [127:0] product;
        multiply_add_64x64 u_mac(.clk(clk),.rst(rst),.a(a),.b(b),.c(q),.o(product));
        always @(posedge clk) q <= product;
        endmodule'''
        op.update(instance='u_mac', x_um=100.0, y_um=100.0)
    report = OrfsRunner(executor, store).run(
        rtl_source=rtl,
        top='probe', clock_period_ns=100, constraint=Constraint(placement=op, units=1000,
        bounds=(5000, 6000, 20000, 20000) if op['kind']=='padding' else (5000,6000,8000,9000)))
    print(report.run_id, report.status, report.reason, list(report.artifacts))
    if report.status != 'OK':
        logs = [ref for name, ref in report.artifacts.items() if name.endswith('_execution')]
        if logs:
            print(store.read_text(logs[-1])[-1800:])
        raise SystemExit(1)
    if op['kind'] == 'macro':
        data = store.read_bytes(report.artifacts['6_final.def'])
        print(next(line for line in data.splitlines() if b'- u_mac ' in line))
        print('命中数', store.read_text(report.artifacts['placement.count']))
