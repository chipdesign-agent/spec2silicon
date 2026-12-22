"""Read back the isolated Aster run and verify archived layout bytes."""
from collections import Counter
from hashlib import sha256
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.seed_rtl_playground import container_info  # noqa: E402
from scripts.run_aster_orfs import DESIGN, REVISION  # noqa: E402
from app.persistence.db_profiles import DatabaseProfile  # noqa: E402
from app.persistence.platform_db import PlatformDatabase, PlatformSettings  # noqa: E402
from app.persistence.space_store import SpaceAdminStore  # noqa: E402
from app.persistence.orfs_run_store import OrfsRunStore  # noqa: E402
from app.persistence.artifact_index import MySQLArtifactIndex, MySQLSettings  # noqa: E402
from app.storage.artifact_store import ArtifactStore  # noqa: E402
from app.storage.minio_backend import MinioArtifactBackend, MinioSettings  # noqa: E402
from app.tools.eda.physical_risk import collect_physical_risk  # noqa: E402

instance_path = ROOT / "scratch/unified-live-b3e9e489df33/instance.json"
instance = json.loads(instance_path.read_text(encoding="utf-8"))
assert instance["schema"] == "cda_unified_scratch_b3e9e489df33"
mysql = container_info(instance["containers"]["mysql"])
minio = container_info(instance["containers"]["minio"])
env = lambda container: dict(item.split("=", 1) for item in container["Config"]["Env"] if "=" in item)
sql, obj = mysql["NetworkSettings"]["Ports"]["3306/tcp"][0], minio["NetworkSettings"]["Ports"]["9000/tcp"][0]
assert sql["HostIp"] == obj["HostIp"] == "127.0.0.1"
profile = DatabaseProfile.SCRATCH
cfg = dict(host="127.0.0.1", port=int(sql["HostPort"]), user="root",
           password=env(mysql)["MYSQL_ROOT_PASSWORD"], database=instance["schema"])
db = PlatformDatabase(PlatformSettings(**cfg, profile=profile))
scope = SpaceAdminStore(db).resolve_workspace(*instance["scope"])
backend = MinioArtifactBackend(MinioSettings(f"127.0.0.1:{obj['HostPort']}", env(minio)["MINIO_ROOT_USER"],
    env(minio)["MINIO_ROOT_PASSWORD"], instance["bucket"], profile=profile))
artifacts = ArtifactStore(instance_path.parent / "artifacts/cache",
    index=MySQLArtifactIndex(MySQLSettings(**cfg, table="artifacts", profile=profile)), backend=backend)


def region_stats(data: bytes, box: dict[str, float]) -> tuple[dict, Counter]:
    """仅统计非填充实例原点及普通 NETS 的线段中心线，不含过孔面积。"""
    x0, y0, x1, y1 = (box[k] for k in ('minX', 'minY', 'maxX', 'maxY'))
    assert b'UNITS DISTANCE MICRONS 1000' in data
    cells = {}
    components = data.split(b'\nCOMPONENTS ', 1)[1].split(b'END COMPONENTS', 1)[0]
    for name, master, x, y in re.findall(
        rb'-\s+(\S+)\s+(\S+)[^;]*?\+ (?:PLACED|FIXED)\s+\(\s*(\d+)\s+(\d+)', components
    ):
        if b'__fill_' not in master:
            cells[name, master] = (int(x), int(y))
    assert cells
    local = {k: v for k, v in cells.items() if x0 <= v[0] <= x1 and y0 <= v[1] <= y1}
    segments = Counter()
    nets = data.split(b'\nNETS ', 1)[1].split(b'END NETS', 1)[0]
    for net in re.split(rb'\n\s*-\s+', nets)[1:]:
        name = net.split(None, 1)[0]
        for layer, path in re.findall(rb'\b(?:ROUTED|NEW)\s+(\S+)\s+([^;]*?)(?=\bNEW\b|;|$)', net):
            prev = None
            for a, b in re.findall(rb'\(\s*(-?\d+|\*)\s+(-?\d+|\*)(?:\s+-?\d+)?\s*\)', path):
                x = prev[0] if a == b'*' else int(a)
                y = prev[1] if b == b'*' else int(b)
                if prev:
                    left, right = sorted((prev[0], x))
                    low, high = sorted((prev[1], y))
                    assert left == right or low == high
                    if left <= x1 and right >= x0 and low <= y1 and high >= y0:
                        clip = (max(left, x0), max(low, y0), min(right, x1), min(high, y1))
                        if clip[:2] != clip[2:]:
                            segments[name, layer, clip] += 1
                prev = x, y
    length = sum((r - l + t - b) * n for (_, _, (l, b, r, t)), n in segments.items())
    print('区域非填充实例、普通布线段数、中心线长度(µm)', len(local), segments.total(), length / 1000)
    return cells, segments


if __name__ == '__main__':
    layouts = {}
    for key in sys.argv[1:] or ['442f1f6c32084e9abf36688485d8110d']:
        run = OrfsRunStore(db).get(scope=scope, run_id=key)
        assert run and run.top_module == 'aster_rv32im'
        if not sys.argv[1:]:
            assert run.design_id == DESIGN and run.revision_id == REVISION
        else:
            assert run.design_id == '448e4bc4563f4c6d82ee497fa9ef75cf'
        print(key, run.status, run.reason, run.revision_id, run.params.get('physical_change'))
        report = run.report
        if not report:
            continue
        print(report.status, report.reason, list(report.artifacts))
        assert not report.signoff and not report.simulation_pass
        for name, ref in report.artifacts.items():
            if name.lower().endswith(('.def', '.gds', '.count')):
                data = artifacts.read_authoritative_bytes(ref)
                assert 'sha256:' + sha256(data).hexdigest() == ref.checksum
                if name == '6_final.def':
                    layouts[key] = (run, data)
                print(name, ref.checksum, data if name.endswith('.count') else len(data))
        print('PPA', report.ppa.model_dump(exclude_none=True) if report.ppa else None)
        print('Route DRC', report.route_drc_violations)
        print('Risk states', {f.category: f.state for f in collect_physical_risk(run_id=run.run_id,
            revision_id=run.revision_id, status=run.status, report=report).findings})
    if len(layouts) == 2:
        trial, new = next(pair for pair in layouts.values() if pair[0].params.get('physical_change'))
        change = trial.params['physical_change']
        base, old = layouts[change['baseline_run_id']]
        region = change['region']
        assert base.revision_id == trial.revision_id and region['um_per_dbu'] == 0.001
        assert region['def_checksum'] == base.report.artifacts['6_final.def'].checksum
        box = region['bbox_dbu']
        before, wires = region_stats(old, box)
        after, updated = region_stats(new, box)
        selected = {k for k, (x, y) in before.items() if box['minX'] <= x <= box['maxX'] and box['minY'] <= y <= box['maxY']}
        common = before.keys() & after.keys()
        moved = {k for k in common if before[k] != after[k]}
        print('全版同名同型号非填充实例、移动数、基准区域匹配数、其中移动数', len(common), len(moved), len(selected & common), len(selected & moved))
        print('区域线段移除、新增', (wires - updated).total(), (updated - wires).total())
