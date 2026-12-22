# ChipDesign 访问控制 P0 修复与上线检查

对应 [审计报告 A1–A8](access-control-audit-2026-12-18.md)。沿用现有租户、项目、工作区层级，四种角色和直接成员关系。没有生产 DDL、自动数据迁移或新的 API 路径。

| 项目 | 实际规则 | 主要实现 |
|---|---|---|
| A1 | 成员变更、工作区公开与服务凭据管理限用户。新工作区只接受用户所有者，API 原子创建所有者开发权限。服务令牌仍可按本身范围执行工程任务 | `authorization.py`、`bootstrap.py`、`app/api/v3/app.py`、`space_store.py` |
| A2 | 团队成员治理要求 tenant_admin。项目允许 project_admin 或继承的更高角色。覆盖时检查新旧两端。人工撤销、降级前必须保留同级可用的直接人工管理员。所有者可以恢复自己的 developer，不能降低或删除 | `app/security/membership_service.py`、`authorization.py` |
| A3 | 人工授权和组授权不能相互接管。同一范围相同规则合并，不同规则拒绝。数据库配置激活或回滚时核对发布人的管理权、实际范围和 owner。工作区组授权最多 viewer，新的工作区规则只接受所有者发布的共享范围 | `identity_config_service.py`、`oidc.py`、`space_store.py`、`identity_store.py` |
| A4 | 认证、启停、执行复核按相同次序锁定 Token 主表及上下文，更新最后使用时间不会覆盖停用。永久撤销仍优先 | `identity_store.py`、`identity_admin.py` |
| A5 | 服务会话仅投影凭据的唯一绑定，复核实际 owner 和可见性。同名主体的其他绑定不参与 | `app/api/v3/app.py` 的 `_spaces` |
| A6 | 统一 Worker、ORFS 和配对试验复用执行校验。ORFS 只保存主体、认证方式、范围与凭据 ID。提交、领取、结果发布前复核，试验每次推进前也复核 | `execution_authorization.py`、`orfs_manager.py`、`orfs_experiments.py` |
| A7 | 先校验管理范围，再读锁定的目标。成员、来源与成功审计共用事务。拒绝事件在回滚后单独记录 | `membership_service.py`、`space_store.py` |
| A8 | 首次归属复核统一历史、当前 v2 原始行、设计绑定及源摘要。已有证明必须完全匹配。无证明时检查部署审批，再读取产物清单。同范围同 owner 重试幂等 | `app/persistence/legacy_store.py` |

## 上线前盘点

由部署管理员在目标库只读核对。下面的查询不返回凭据内容。

```sql
SELECT tenant_id, project_id, workspace_id, owner_subject
FROM platform_workspaces WHERE owner_subject LIKE 'service:%';

SELECT scope_key, COUNT(*) AS group_writers
FROM platform_memberships
WHERE source='idp_group' AND workspace_id IS NOT NULL AND role='developer'
GROUP BY scope_key;

SELECT COUNT(*) AS old_pending
FROM platform_orfs_runs
WHERE status='pending' AND JSON_EXTRACT(params_json, '$.authorization') IS NULL;
```

- **历史服务所有者**。保留历史读取和合法范围内的 CI 凭据。交接时由项目管理员为指定用户建立工作区，按现有受控导出与导入流程迁移设计，重新配置 CI 并验证。保留原空间和历史证据，完成核对后撤销旧凭据。不要直接修改 owner 字段，冻结的范围、历史证据和凭据都包含所有者。
- **组映射写权限**。已有工作区组写权限在读取时按 viewer 计算。需要继续写入的成员应先移除该组映射并重新登录同步，再由所有者手动授权。已有人工授权继续优先。组同步仍发生在登录时。发布或回滚前应核对发布账号在每个目标范围的权限。
- **管理员交接**。先为另一名有效用户授予同层级管理员并验证能登录，再撤销旧绑定。服务账号、临时组授权、停用或待改密的账号不能充当备用管理员。开发模式只认可该模式的固定本地主体。账号应急停用、IdP 撤权独立生效，不自动生成替补权限。已无管理员的范围需要经过部署端受控 bootstrap 恢复。
- **后台任务**。上线前排空旧队列。缺少冻结委托的旧 ORFS 待执行项被领取后会失败，需从原设计版本重新提交。已启动的外部进程可能运行到下一检查点，撤权后不能发布成功报告。历史完成项保持不变。撤销用户成员关系与撤销独立服务令牌是两项不同操作。

## 无归属 v2 历史的首次映射

部署管理员应在可信备份中确认源记录及目标所有者。可按以下条件查找候选记录。查到记录本身不代表审批通过。

```sql
SELECT legacy_id, source_sha256 FROM platform_unified_history
WHERE source='v2_mysql' AND scope_key IS NULL AND scope_evidence_json IS NULL
  AND design_revision_id IS NULL AND JSON_EXTRACT(evidence_json,'$.binding_present')=CAST('false' AS JSON);
```

仅在受控迁移窗口为服务进程设置 `CDA_LEGACY_RUN_APPROVALS`。它是以精确旧 Run ID 为键的 JSON 对象，值包括上面核对过的 `source_sha256` 和完整的 `scope`，其中 `level` 为 `workspace`，并包含 `tenant`、`project`、`workspace`、`owner`。禁止通配。默认没有任何审批。服务应用该配置后，具备目标管理权的人员调用原映射接口。完成后清除审批并重载。摘要不匹配、未经回填、已绑定到别处或私有变异记录均不能通过这种方式认领。
