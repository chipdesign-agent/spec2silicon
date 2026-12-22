import type { OrfsRunView } from "../../api/orfs";
import type { regionDiff } from "../../lib/physical/regionReview";
import { useI18n } from "../../i18n/I18nContext";
import "./physicalChange.css";

type Value = number | null | undefined;
type Row = [string, Value, Value];
const fmt=(v:Value)=>v == null ? "—" : String(Number(v.toPrecision(5)));

export function ChangeComparison({run,base,local}:{
  run:OrfsRunView; base?:OrfsRunView; local?:Awaited<ReturnType<typeof regionDiff>> | null;
}) {
  const zh=useI18n().lang==="zh";
  const trial=run.change;
  if (!trial) return null;
  const a=base?.report, b=run.report, x=a?.ppa, y=b?.ppa;
  const clockChanged=trial.before.clock_period_ns!==trial.after.clock_period_ns;
  const rows:Row[]=[
    ["Core %",trial.before.core_utilization,trial.after.core_utilization],
    ["Clock ns",trial.before.clock_period_ns,trial.after.clock_period_ns],
  ];
  if(local) rows.push(
    [zh?"实例原点":"Origins",local.before.cells,local.after.cells],
    [zh?"原点/µm²":"Origins/µm²",local.before.origins_per_um2,local.after.origins_per_um2],
    [zh?"框内线长 µm":"Wire µm",local.before.wire_um,local.after.wire_um],
  );
  if (b && run.status==="succeeded") rows.push(
    ["Area µm²",x?.instance_area_um2,y?.instance_area_um2],
    ["Power W",x?.power_total_w,y?.power_total_w],
    ["Setup WS ns",x?.setup_ws_ns,y?.setup_ws_ns],["TNS ns",x?.setup_tns_ns,y?.setup_tns_ns],
    ["Hold WS ns",x?.hold_ws_ns,y?.hold_ws_ns],["TNS hold ns",x?.hold_tns_ns,y?.hold_tns_ns],
    ["Route DRC",a?.routeDrcViolations,b.routeDrcViolations],
  );
  return <div className="physical-change">
    <strong title={trial.baseline_run_id+" → "+run.runId}>{trial.baseline_run_id.slice(0,8)} → {run.runId.slice(0,8)}</strong>
    {clockChanged && <small>{zh?"时钟目标已变，时序余量不可按同一约束比较。":"Clock target changed. Slack is under different constraints."}</small>}
    <table><thead><tr><th>ORFS</th><th>{zh?"原值":"Base"}</th><th>{zh?"新值":"Trial"}</th><th>Δ</th></tr></thead>
      <tbody>{rows.map(([label,old,next])=>{
        const diff=old==null||next==null?null:next-old;
        return <tr key={label}><td>{label}</td><td title={old?.toString()}>{fmt(old)}</td>
          <td title={next?.toString()}>{fmt(next)}</td><td>{diff && diff>0?"+":""}{fmt(diff)}</td></tr>;
      })}</tbody>
    </table>
    <small>{zh?"PPA / DRC 为整版报告，区域按原坐标统计。":"Run-wide PPA / DRC. Region fixed in physical coordinates."} · signoff: false</small>
  </div>;
}
