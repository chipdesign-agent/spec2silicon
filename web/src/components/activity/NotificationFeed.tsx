import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import type { NotificationEntry, WorkspaceClient } from "../../api/workspace";
import { useAbortableLoad } from "../../hooks/useAbortableLoad";
import { CapabilityNotice } from "../CapabilityNotice";

export interface NotificationFeedProps {
  api: WorkspaceClient;
  /** 固定到单个 Run（Run 详情页的活动小节）；不传就是工作区级跨 Run 活动流。 */
  runId?: string;
  /** Run 详情链接前缀，例如 `/w/acme/chip/main`。 */
  root: string;
  /** 面板标题；工作区页与 Run 页措辞不同，但数据口径完全一致。 */
  heading?: string;
}

/** 单页大小；服务端 `MAX_FEED_LIMIT` 为 100，默认页大小 50。 */
const PAGE_LIMIT = 50;

/**
 * 持久活动通知：读 `GET …/notifications`，也就是与状态变更同事务落库的事件行。
 *
 * 这里的每一行都在用户离开页面之后依然存在，与 SSE 实时控制台是两码事：
 * * 种类下拉用服务端回显的 `available_kinds`，本地抄一份 `EVENT_KINDS` 必然漂移；
 * * `total` 是过滤命中的总量，与已加载页数无关；
 * * `complete=false` 说明服务端没配游标签名密钥、只服务了第一页，
 *   此时绝不把这一页说成全部；
 * * 事件表按保留期清理，所以这里从来不是完整历史归档。
 */
export function NotificationFeed({ api, runId, root, heading = "Persistent activity" }: NotificationFeedProps) {
  const [kind, setKind] = useState("");
  const [extra, setExtra] = useState<NotificationEntry[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<unknown>(null);

  const query = useMemo(() => ({
    kinds: kind ? [kind] : [],
    run_id: runId ?? null,
    limit: PAGE_LIMIT,
  }), [kind, runId]);

  const feed = useAbortableLoad((signal) => api.notifications(query, signal), [api, query]);

  // 条件一变，服务端游标的绑定就换了：上一轮续页出来的行必须作废。
  useEffect(() => {
    setExtra([]);
    setNextCursor(feed.data?.next_cursor ?? null);
    setMoreError(null);
  }, [feed.data]);

  const items = useMemo(() => [...(feed.data?.items ?? []), ...extra], [feed.data, extra]);
  const total = feed.data?.total ?? 0;
  const kinds = feed.data?.available_kinds ?? (kind ? [kind] : []);

  const loadOlder = async () => {
    if (!nextCursor || loadingMore) return;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const page = await api.notifications({ ...query, cursor: nextCursor });
      setExtra((previous) => [...previous, ...page.items]);
      setNextCursor(page.next_cursor);
    } catch (error) {
      setMoreError(error);
    } finally {
      setLoadingMore(false);
    }
  };

  return <section className="panel stack" aria-label={heading}>
    <header className="row wrap"><h2>{heading}</h2>
      <span role="status">{feed.loading && !feed.data ? "Loading activity…" : `${items.length} of ${total} recorded events`}</span>
      <button type="button" onClick={feed.refresh} disabled={feed.loading}>Refresh</button></header>
    <CapabilityNotice error={feed.error} onRetry={feed.refresh} capability="Persistent activity" />
    {feed.error && feed.data ? <p role="status" className="muted">Showing the last loaded page. Refresh failed.</p> : null}
    <div className="row wrap"><label>Event kind <select value={kind} onChange={(e) => setKind(e.target.value)}>
      <option value="">Notification kinds</option>
      {kinds.map((value) => <option key={value}>{value}</option>)}</select></label></div>
    <p className="muted">These rows come from the persisted event table written alongside each state change, so they are still here after the live stream ends. Kind filtering and paging run on the service across the whole retained window.</p>
    {items.length ? <ul className="notification-list">
      {items.map((entry) => {
        const at = new Date(entry.created_at);
        return <li key={entry.event_id}>
          <div className="row wrap">
            <span className="state-badge">{entry.kind}</span>
            <span>{Number.isFinite(at.getTime()) ? at.toLocaleString() : entry.created_at}</span>
            <Link to={`${root}/runs/${entry.run_id}`}><code>{entry.run_id}</code></Link>
            <span className="muted">seq {entry.seq}{entry.job_id ? ` · job ${entry.job_id}` : ""}</span>
          </div>
          <details><summary>Event payload</summary><pre>{JSON.stringify(entry.payload, null, 2)}</pre></details>
        </li>;
      })}
    </ul> : null}
    {!items.length && !feed.loading && !feed.error ? <p role="status">No events recorded in the retained window for these filters.</p> : null}
    {nextCursor ? <button type="button" className="button align-start" onClick={loadOlder} disabled={loadingMore}>
      {loadingMore ? "Loading older events…" : "Load older events"}</button> : null}
    {moreError ? <p role="alert" className="inline-error">Loading older events failed. The rows already shown are unchanged.</p> : null}
    {feed.data && !feed.data.complete ? <p role="status" className="inline-error">
      The service could not issue a continuation cursor, so only the first page is shown even though {total} events match.
    </p> : null}
    {feed.data ? <p className="muted">Events are retained for {feed.data.retention_days} days; older activity is pruned and is not a complete history archive.</p> : null}
  </section>;
}
