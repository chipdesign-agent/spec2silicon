"""企业平台数据库（A–E 批）：连接、事务与表结构。

与 Artifact 索引的关系：

* 复用同一套 profile 配置（``CDA_MYSQL_PROFILE`` + ``CDA_MYSQL_<PROFILE>_*``，
  见 :mod:`app.persistence.db_profiles`），但使用独立的连接与表集合；
* 平台表保存身份、空间、成员、会话、审计与调度元数据，**不保存** Artifact
  字节或源码内容；
* 阶段 4 起 DDL 只在迁移命令里执行（:meth:`PlatformDatabase.apply_schema`）；
  服务启动只调用 :meth:`PlatformDatabase.ensure_schema` 做只读校验，缺表或
  版本不符一律 fail-closed，不做隐式升级。

事务与锁：

* 调度相关的领取必须在 :meth:`PlatformDatabase.transaction` 中完成，并按
  「用户 → 工作区 → 项目 → 团队 → host」的**固定顺序**加行锁，避免死锁；
* 本模块只提供连接与事务边界，业务语义在调用方实现。
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Any

import pymysql
from pymysql.cursors import DictCursor

from app.errors import ConfigurationError, StorageBackendError
from app.persistence.db_profiles import (
    DatabaseProfile,
    credentials_from_env,
    require_disposable,
    require_disposable_name,
    require_unified_schema_target,
)
from app.persistence.schema import (
    MIGRATION_HINT,
    MIGRATIONS_TABLE,
    Migration,
    apply_migrations,
    table_names,
    verify_migrations,
)
from app.persistence.unified_schema import UNIFIED_MIGRATIONS
from app.persistence.identity_schema import IDENTITY_MIGRATIONS
from app.persistence.model_connection_schema import MODEL_MIGRATIONS
from app.persistence.provision_schema import PROVISION_MIGRATIONS

SCHEMA_VERSION = 1
SCHEMA_TABLE = "platform_schema"

#: 作用域键最长 ``tenant/project/workspace`` = 75 字符，留出余量。
SCOPE_KEY_LENGTH = 120
SUBJECT_LENGTH = 128
SCOPE_ID_LENGTH = 24

DDL: tuple[str, ...] = (
    f"""
    CREATE TABLE IF NOT EXISTS `{SCHEMA_TABLE}` (
        version INT NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_tenants` (
        tenant_id    VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        display_name VARCHAR(200) NOT NULL,
        created_at   DATETIME(6) NOT NULL,
        PRIMARY KEY (tenant_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_projects` (
        tenant_id    VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id   VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        display_name VARCHAR(200) NOT NULL,
        created_at   DATETIME(6) NOT NULL,
        PRIMARY KEY (tenant_id, project_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_workspaces` (
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id    VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        workspace_id  VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        visibility    VARCHAR(16) NOT NULL DEFAULT 'private',
        display_name  VARCHAR(200) NOT NULL,
        created_at    DATETIME(6) NOT NULL,
        PRIMARY KEY (tenant_id, project_id, workspace_id),
        KEY platform_workspaces_owner (owner_subject)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_memberships` (
        subject       VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        scope_key     VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        scope_level   VARCHAR(16) NOT NULL,
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id    VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id  VARCHAR({SCOPE_ID_LENGTH}) NULL,
        role          VARCHAR(32) NOT NULL,
        source        VARCHAR(16) NOT NULL DEFAULT 'manual',
        created_at    DATETIME(6) NOT NULL,
        updated_at    DATETIME(6) NOT NULL,
        PRIMARY KEY (subject, scope_key),
        KEY platform_memberships_tenant (tenant_id, scope_level),
        KEY platform_memberships_source (subject, source)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_sessions` (
        token_hash   CHAR(71) NOT NULL,
        csrf_token   VARCHAR(64) NOT NULL,
        subject      VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        kind         VARCHAR(16) NOT NULL,
        issuer       VARCHAR(512) NOT NULL DEFAULT '',
        display_name VARCHAR(200) NULL,
        created_at   DATETIME(6) NOT NULL,
        expires_at   DATETIME(6) NOT NULL,
        last_seen_at DATETIME(6) NULL,
        revoked_at   DATETIME(6) NULL,
        PRIMARY KEY (token_hash),
        KEY platform_sessions_subject (subject),
        KEY platform_sessions_expiry (expires_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_login_attempts` (
        state_hash    CHAR(71) NOT NULL,
        nonce         VARCHAR(128) NOT NULL,
        code_verifier VARCHAR(200) NOT NULL,
        return_to     VARCHAR(512) NOT NULL,
        created_at    DATETIME(6) NOT NULL,
        expires_at    DATETIME(6) NOT NULL,
        consumed_at   DATETIME(6) NULL,
        PRIMARY KEY (state_hash),
        KEY platform_login_attempts_expiry (expires_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_service_tokens` (
        token_id    VARCHAR(64) NOT NULL,
        token_hash  CHAR(71) NOT NULL,
        subject     VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        scope_key   VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        scope_level VARCHAR(16) NOT NULL,
        tenant_id   VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id  VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id VARCHAR({SCOPE_ID_LENGTH}) NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NULL,
        role        VARCHAR(32) NOT NULL,
        created_at  DATETIME(6) NOT NULL,
        expires_at  DATETIME(6) NOT NULL,
        revoked_at  DATETIME(6) NULL,
        PRIMARY KEY (token_id),
        UNIQUE KEY platform_service_tokens_hash (token_hash),
        KEY platform_service_tokens_subject (subject)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_audit` (
        audit_id     BIGINT NOT NULL AUTO_INCREMENT,
        subject      VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        action       VARCHAR(48) NOT NULL,
        scope_key    VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        scope_level  VARCHAR(16) NOT NULL,
        tenant_id    VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id   VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id VARCHAR({SCOPE_ID_LENGTH}) NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NULL,
        target_type  VARCHAR(64) NOT NULL DEFAULT '',
        target_id    VARCHAR(200) NOT NULL DEFAULT '',
        outcome      VARCHAR(16) NOT NULL,
        reason       VARCHAR(200) NOT NULL DEFAULT '',
        request_id   VARCHAR(128) NOT NULL DEFAULT '',
        context_json MEDIUMTEXT NOT NULL,
        created_at   DATETIME(6) NOT NULL,
        PRIMARY KEY (audit_id),
        KEY platform_audit_subject (subject, created_at),
        KEY platform_audit_tenant (tenant_id, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_legacy_runs` (
        legacy_run_id VARCHAR(128) NOT NULL,
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id    VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        workspace_id  VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        mapped_by     VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        note          VARCHAR(200) NOT NULL DEFAULT '',
        mapped_at     DATETIME(6) NOT NULL,
        PRIMARY KEY (legacy_run_id),
        KEY platform_legacy_runs_scope (tenant_id, project_id, workspace_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    # ------------------------------------------------------------------ 调度（B 批）
    f"""
    CREATE TABLE IF NOT EXISTS `platform_jobs` (
        job_id            CHAR(32) NOT NULL,
        scope_key         VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        scope_level       VARCHAR(16) NOT NULL,
        tenant_id         VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id        VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id      VARCHAR({SCOPE_ID_LENGTH}) NULL,
        owner_subject     VARCHAR({SUBJECT_LENGTH}) NULL,
        subject           VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        idempotency_key   VARCHAR(128) NOT NULL,
        request_hash      CHAR(71) NOT NULL,
        request_json      MEDIUMTEXT NOT NULL,
        state             VARCHAR(16) NOT NULL,
        outcome           VARCHAR(16) NULL,
        reason            VARCHAR(200) NOT NULL DEFAULT '',
        priority          INT NOT NULL DEFAULT 0,
        requested_cpus    SMALLINT NOT NULL,
        requested_memory_mib INT NOT NULL,
        requested_timeout_s  INT NOT NULL,
        approved_cpus     SMALLINT NOT NULL,
        approved_memory_mib  INT NOT NULL,
        approved_timeout_s   INT NOT NULL,
        clamp_json        TEXT NOT NULL,
        base_run_id       VARCHAR(64) NULL,
        attempt           INT NOT NULL DEFAULT 1,
        fencing_token     BIGINT NOT NULL DEFAULT 0,
        worker_id         VARCHAR(64) NULL,
        host_id           VARCHAR(64) NULL,
        queued_at         DATETIME(6) NOT NULL,
        deadline_at       DATETIME(6) NOT NULL,
        started_at        DATETIME(6) NULL,
        finished_at       DATETIME(6) NULL,
        PRIMARY KEY (job_id),
        UNIQUE KEY platform_jobs_idem (scope_key, subject, idempotency_key),
        KEY platform_jobs_state (state, priority, queued_at),
        KEY platform_jobs_tenant (tenant_id, state, queued_at),
        KEY platform_jobs_scope (scope_key, queued_at),
        KEY platform_jobs_worker (worker_id, state)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_attempts` (
        attempt_id    CHAR(32) NOT NULL,
        job_id        CHAR(32) NOT NULL,
        attempt       INT NOT NULL,
        fencing_token BIGINT NOT NULL,
        worker_id     VARCHAR(64) NOT NULL,
        host_id       VARCHAR(64) NOT NULL,
        state         VARCHAR(16) NOT NULL,
        outcome       VARCHAR(16) NULL,
        reason        VARCHAR(200) NOT NULL DEFAULT '',
        started_at    DATETIME(6) NOT NULL,
        finished_at   DATETIME(6) NULL,
        PRIMARY KEY (attempt_id),
        UNIQUE KEY platform_attempts_job (job_id, attempt),
        KEY platform_attempts_worker (worker_id, state)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_resource_leases` (
        lease_id      CHAR(32) NOT NULL,
        job_id        CHAR(32) NOT NULL,
        attempt       INT NOT NULL,
        fencing_token BIGINT NOT NULL,
        scope_key     VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id    VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id  VARCHAR({SCOPE_ID_LENGTH}) NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NULL,
        subject       VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        host_id       VARCHAR(64) NOT NULL,
        cpus          SMALLINT NOT NULL,
        memory_mib    INT NOT NULL,
        acquired_at   DATETIME(6) NOT NULL,
        released_at   DATETIME(6) NULL,
        released_by   VARCHAR(64) NOT NULL DEFAULT '',
        PRIMARY KEY (lease_id),
        UNIQUE KEY platform_resource_leases_job (job_id, attempt),
        KEY platform_resource_leases_active (released_at, scope_key),
        KEY platform_resource_leases_subject (released_at, subject),
        KEY platform_resource_leases_tenant (released_at, tenant_id),
        KEY platform_resource_leases_host (released_at, host_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_quotas` (
        quota_key     VARCHAR(160) NOT NULL,
        kind          VARCHAR(16) NOT NULL,
        max_concurrent SMALLINT NOT NULL,
        max_cpus      SMALLINT NOT NULL,
        max_memory_mib INT NOT NULL,
        updated_at    DATETIME(6) NOT NULL,
        PRIMARY KEY (quota_key),
        KEY platform_quotas_kind (kind)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_hosts` (
        host_id       VARCHAR(64) NOT NULL,
        capacity_cpus SMALLINT NOT NULL,
        capacity_memory_mib INT NOT NULL,
        reserved_cpus SMALLINT NOT NULL DEFAULT 1,
        reserved_memory_mib INT NOT NULL DEFAULT 1024,
        updated_at    DATETIME(6) NOT NULL,
        PRIMARY KEY (host_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_worker_leases` (
        worker_id     VARCHAR(64) NOT NULL,
        host_id       VARCHAR(64) NOT NULL,
        state         VARCHAR(16) NOT NULL,
        capacity_cpus SMALLINT NOT NULL,
        capacity_memory_mib INT NOT NULL,
        started_at    DATETIME(6) NOT NULL,
        heartbeat_at  DATETIME(6) NOT NULL,
        expires_at    DATETIME(6) NOT NULL,
        last_job_id   CHAR(32) NULL,
        PRIMARY KEY (worker_id),
        KEY platform_worker_leases_expiry (state, expires_at),
        KEY platform_worker_leases_host (host_id, state)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_scheduler_leases` (
        lease_name    VARCHAR(32) NOT NULL,
        holder        VARCHAR(64) NOT NULL,
        fencing_token BIGINT NOT NULL,
        acquired_at   DATETIME(6) NOT NULL,
        expires_at    DATETIME(6) NOT NULL,
        PRIMARY KEY (lease_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_tenant_rotation` (
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        last_served_at DATETIME(6) NULL,
        PRIMARY KEY (tenant_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    # ------------------------------------------------------------------ 受管容器与事件（C 批）
    f"""
    CREATE TABLE IF NOT EXISTS `platform_executions` (
        execution_id  CHAR(32) NOT NULL,
        job_id        CHAR(32) NOT NULL,
        attempt       INT NOT NULL,
        fencing_token BIGINT NOT NULL,
        scope_key     VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id    VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id  VARCHAR({SCOPE_ID_LENGTH}) NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NULL,
        subject       VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        stage         VARCHAR(32) NOT NULL,
        container_id  VARCHAR(64) NOT NULL,
        container_name VARCHAR(64) NOT NULL,
        image_reference VARCHAR(200) NOT NULL,
        image_id      CHAR(71) NOT NULL,
        state         VARCHAR(16) NOT NULL,
        exit_code     INT NULL,
        failure_class VARCHAR(32) NULL,
        oom_killed    TINYINT NULL,
        approved_cpus SMALLINT NOT NULL,
        approved_memory_mib INT NOT NULL,
        observed_cpus DECIMAL(6,2) NULL,
        observed_memory_mib INT NULL,
        log_ref       VARCHAR(200) NULL,
        started_at    DATETIME(6) NULL,
        finished_at   DATETIME(6) NULL,
        PRIMARY KEY (execution_id),
        UNIQUE KEY platform_executions_job (job_id, attempt, stage),
        KEY platform_executions_container (container_id),
        KEY platform_executions_scope (scope_key, started_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_run_cursors` (
        run_id    VARCHAR(128) NOT NULL,
        last_seq  BIGINT NOT NULL,
        PRIMARY KEY (run_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_run_events` (
        event_id    BIGINT NOT NULL AUTO_INCREMENT,
        scope_key   VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        tenant_id   VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id  VARCHAR({SCOPE_ID_LENGTH}) NULL,
        workspace_id VARCHAR({SCOPE_ID_LENGTH}) NULL,
        owner_subject VARCHAR({SUBJECT_LENGTH}) NULL,
        run_id      VARCHAR(128) NOT NULL,
        job_id      CHAR(32) NULL,
        seq         BIGINT NOT NULL,
        kind        VARCHAR(48) NOT NULL,
        payload_json TEXT NOT NULL,
        created_at  DATETIME(6) NOT NULL,
        PRIMARY KEY (event_id),
        UNIQUE KEY platform_run_events_seq (run_id, seq),
        KEY platform_run_events_scope (scope_key, run_id, seq),
        KEY platform_run_events_created (created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_metrics_samples` (
        sample_id     BIGINT NOT NULL AUTO_INCREMENT,
        execution_id  CHAR(32) NOT NULL,
        container_id  VARCHAR(64) NOT NULL,
        sampled_at    DATETIME(6) NOT NULL,
        cpu_percent   DECIMAL(8,3) NULL,
        cpus_used     DECIMAL(8,4) NULL,
        memory_used_mib INT NULL,
        memory_limit_mib INT NULL,
        pids          INT NULL,
        sampled_max   TINYINT NOT NULL DEFAULT 0,
        PRIMARY KEY (sample_id),
        KEY platform_metrics_execution (execution_id, sampled_at),
        KEY platform_metrics_container (container_id, sampled_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_registry_entries` (
        entry_id         VARCHAR(64) NOT NULL,
        tenant_id        VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id       VARCHAR({SCOPE_ID_LENGTH}) NULL,
        scope_key        VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        kind             VARCHAR(24) NOT NULL,
        source_kind      VARCHAR(24) NOT NULL,
        ecosystem        VARCHAR(32) NOT NULL,
        transport        VARCHAR(24) NOT NULL,
        display_name     VARCHAR(200) NOT NULL,
        description      VARCHAR(1000) NOT NULL,
        priority         INT NOT NULL DEFAULT 100,
        status           VARCHAR(16) NOT NULL,
        current_revision INT NOT NULL,
        created_by       VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        created_at       DATETIME(6) NOT NULL,
        updated_at       DATETIME(6) NOT NULL,
        PRIMARY KEY (tenant_id, entry_id),
        KEY platform_registry_scope (tenant_id, project_id, status),
        KEY platform_registry_kind (tenant_id, kind, status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_registry_revisions` (
        tenant_id     VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        entry_id      VARCHAR(64) NOT NULL,
        revision      INT NOT NULL,
        adapter       VARCHAR(64) NOT NULL,
        parser        VARCHAR(64) NOT NULL,
        schema_digest CHAR(71) NULL,
        command_name  VARCHAR(32) NULL,
        image_digest  CHAR(71) NULL,
        endpoint_ref  VARCHAR(512) NULL,
        secret_ref    VARCHAR(256) NULL,
        capabilities_json TEXT NOT NULL,
        params_json   TEXT NOT NULL,
        note          VARCHAR(1000) NOT NULL,
        created_by    VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        created_at    DATETIME(6) NOT NULL,
        PRIMARY KEY (tenant_id, entry_id, revision)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_registry_health` (
        tenant_id  VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        entry_id   VARCHAR(64) NOT NULL,
        revision   INT NOT NULL,
        state      VARCHAR(16) NOT NULL,
        detail     VARCHAR(500) NOT NULL,
        source     VARCHAR(64) NOT NULL,
        checked_at DATETIME(6) NOT NULL,
        expires_at DATETIME(6) NOT NULL,
        PRIMARY KEY (tenant_id, entry_id, revision),
        KEY platform_registry_health_expiry (expires_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_tool_bindings` (
        binding_id        CHAR(32) NOT NULL,
        tenant_id         VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id        VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        workspace_id      VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        scope_key         VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        owner_subject     VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        run_id            VARCHAR(128) NOT NULL,
        stage             VARCHAR(16) NOT NULL,
        requested_entry_id VARCHAR(64) NULL,
        requested_revision INT NULL,
        entry_id          VARCHAR(64) NOT NULL,
        revision          INT NOT NULL,
        fallback          TINYINT NOT NULL DEFAULT 0,
        fallback_reason   VARCHAR(200) NOT NULL,
        params_json       TEXT NOT NULL,
        evidence_checksum CHAR(71) NULL,
        created_by        VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        created_at        DATETIME(6) NOT NULL,
        invalidated_at    DATETIME(6) NULL,
        invalid_reason    VARCHAR(200) NOT NULL,
        PRIMARY KEY (binding_id),
        UNIQUE KEY platform_tool_bindings_stage (scope_key, run_id, stage),
        KEY platform_tool_bindings_entry (tenant_id, entry_id, revision),
        KEY platform_tool_bindings_run (scope_key, run_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_gateway_endpoints` (
        endpoint_id    VARCHAR(64) NOT NULL,
        tenant_id      VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id     VARCHAR({SCOPE_ID_LENGTH}) NULL,
        scope_key      VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        protocol       VARCHAR(16) NOT NULL,
        target_json    TEXT NOT NULL,
        host_allowlist_json TEXT NOT NULL,
        allow_private  TINYINT NOT NULL DEFAULT 0,
        private_reason VARCHAR(500) NOT NULL,
        allow_plain_http TINYINT NOT NULL DEFAULT 0,
        max_redirects  INT NOT NULL DEFAULT 0,
        state          VARCHAR(16) NOT NULL,
        requested_by   VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        approved_by    VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        approved_at    DATETIME(6) NULL,
        expires_at     DATETIME(6) NULL,
        note           VARCHAR(1000) NOT NULL,
        created_at     DATETIME(6) NOT NULL,
        updated_at     DATETIME(6) NOT NULL,
        PRIMARY KEY (scope_key, endpoint_id),
        KEY platform_gateway_endpoints_state (tenant_id, state)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_plugin_manifests` (
        scope_key          VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        tenant_id          VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id         VARCHAR({SCOPE_ID_LENGTH}) NULL,
        plugin_id          VARCHAR(64) NOT NULL,
        version            VARCHAR(40) NOT NULL,
        kind               VARCHAR(24) NOT NULL,
        adapter            VARCHAR(64) NOT NULL,
        parser             VARCHAR(64) NOT NULL,
        schema_digest      CHAR(71) NULL,
        image_digest       CHAR(71) NOT NULL,
        capabilities_json  TEXT NOT NULL,
        command_names_json TEXT NOT NULL,
        profiles_json      TEXT NOT NULL,
        source_license     VARCHAR(200) NOT NULL,
        manifest_checksum  CHAR(71) NOT NULL,
        status             VARCHAR(16) NOT NULL,
        reviewed_build     TINYINT NOT NULL DEFAULT 0,
        submitted_by       VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        submitted_at       DATETIME(6) NOT NULL,
        decided_by         VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        decided_at         DATETIME(6) NULL,
        note               VARCHAR(1000) NOT NULL,
        created_at         DATETIME(6) NOT NULL,
        updated_at         DATETIME(6) NOT NULL,
        PRIMARY KEY (scope_key, plugin_id, version),
        KEY platform_plugin_manifests_status (tenant_id, status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_component_releases` (
        release_id   CHAR(32) NOT NULL,
        scope_key    VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        tenant_id    VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id   VARCHAR({SCOPE_ID_LENGTH}) NULL,
        plugin_id    VARCHAR(64) NOT NULL,
        version      VARCHAR(40) NOT NULL,
        kind         VARCHAR(16) NOT NULL,
        image_digest CHAR(71) NULL,
        artifact_checksum CHAR(71) NULL,
        profiles_json TEXT NOT NULL,
        source_license VARCHAR(200) NOT NULL,
        approved     TINYINT NOT NULL DEFAULT 0,
        approved_by  VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        approved_at  DATETIME(6) NULL,
        created_by   VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        created_at   DATETIME(6) NOT NULL,
        note         VARCHAR(1000) NOT NULL,
        PRIMARY KEY (release_id),
        KEY platform_component_releases_plugin (scope_key, plugin_id, version)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    f"""
    CREATE TABLE IF NOT EXISTS `platform_canvas_proposals` (
        proposal_id        CHAR(32) NOT NULL,
        scope_key          VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        tenant_id          VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        project_id         VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        workspace_id       VARCHAR({SCOPE_ID_LENGTH}) NOT NULL,
        owner_subject      VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        base_run_id        VARCHAR(64) NOT NULL,
        attempt            INT NOT NULL,
        design_id          VARCHAR(64) NOT NULL,
        node_id            VARCHAR(64) NOT NULL,
        stage              VARCHAR(32) NOT NULL,
        stage_attempt      INT NOT NULL,
        graph_revision     CHAR(71) NOT NULL,
        bundle_digest      CHAR(71) NULL,
        rtl_checksum       CHAR(71) NULL,
        instruction_checksum CHAR(71) NOT NULL,
        patch_checksum     CHAR(71) NOT NULL,
        patch_ref_json     TEXT NOT NULL,
        status             VARCHAR(16) NOT NULL,
        reason             VARCHAR(500) NOT NULL,
        created_by         VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        created_at         DATETIME(6) NOT NULL,
        confirmed_by       VARCHAR({SUBJECT_LENGTH}) NULL,
        confirmed_at       DATETIME(6) NULL,
        rerun_plan_json    TEXT NULL,
        manifest_ref_json  TEXT NULL,
        manifest_checksum  CHAR(71) NULL,
        PRIMARY KEY (proposal_id),
        KEY platform_canvas_proposals_run (scope_key, base_run_id, created_at),
        KEY platform_canvas_proposals_status (tenant_id, status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    # ------------------------------------------------------- 本地开发令牌（阶段 2）
    # 只用于 CDA_AUTH_MODE=local_token：只存哈希，明文只在签发时出现一次。
    # 新增表走 IF NOT EXISTS，属于向后兼容的扩展，因此不提升 SCHEMA_VERSION。
    f"""
    CREATE TABLE IF NOT EXISTS `platform_local_tokens` (
        token_id   CHAR(32) NOT NULL,
        token_hash CHAR(71) NOT NULL,
        subject    VARCHAR({SUBJECT_LENGTH}) NOT NULL,
        label      VARCHAR(80) NOT NULL DEFAULT '',
        one_time   TINYINT(1) NOT NULL DEFAULT 0,
        created_at DATETIME(6) NOT NULL,
        expires_at DATETIME(6) NOT NULL,
        used_at    DATETIME(6) NULL,
        revoked_at DATETIME(6) NULL,
        PRIMARY KEY (token_id),
        UNIQUE KEY platform_local_tokens_hash (token_hash),
        KEY platform_local_tokens_subject (subject)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    # 仿真证据（阶段 3）：只新增表，不改变历史表/列；XML 字节仍走 Artifact。
    f"""
    CREATE TABLE IF NOT EXISTS `platform_simulation_results` (
        execution_id CHAR(32) NOT NULL,
        job_id CHAR(32) NOT NULL,
        attempt INT NOT NULL,
        fencing_token BIGINT NOT NULL,
        scope_key VARCHAR({SCOPE_KEY_LENGTH}) NOT NULL,
        design_id VARCHAR(64) NULL,
        tests INT NULL,
        failures INT NULL,
        skipped INT NULL,
        expected_tests INT NULL,
        verdict VARCHAR(16) NULL,
        outcome VARCHAR(16) NOT NULL,
        reason VARCHAR(200) NOT NULL,
        evidence_json TEXT NOT NULL,
        created_at DATETIME(6) NOT NULL,
        PRIMARY KEY (execution_id),
        KEY platform_simulation_job (scope_key, job_id, attempt)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: 阶段 4：v2 运行元数据入库（报告正文仍只存 Artifact/MinIO）。
#:
#: * ``counts_text`` 是收口时按阶段汇总的仿真计数摘要，列表页只读它，
#:   不去 MinIO 取报告正文；
#: * ``report_ref_json`` 指向报告 Artifact，详情/导出/Canvas 才按需读取并校验
#:   checksum；
#: * ``attempt`` 目前恒为 1（v2 只有一次执行），保留列以便将来续跑不改表。
PLATFORM_RUNS_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `platform_runs` (
        run_id         VARCHAR(64) NOT NULL,
        design         VARCHAR(128) NOT NULL,
        status         VARCHAR(16) NOT NULL,
        request_json   MEDIUMTEXT NOT NULL,
        submitted_at   DATETIME(6) NOT NULL,
        started_at     DATETIME(6) NULL,
        finished_at    DATETIME(6) NULL,
        attempt        INT NOT NULL DEFAULT 1,
        report_ref_json TEXT NULL,
        errors_json    MEDIUMTEXT NOT NULL,
        history_json   MEDIUMTEXT NOT NULL,
        isolation_json MEDIUMTEXT NOT NULL,
        counts_text    VARCHAR(512) NULL,
        created_at     DATETIME(6) NOT NULL,
        updated_at     DATETIME(6) NOT NULL,
        PRIMARY KEY (run_id),
        KEY platform_runs_status (status, submitted_at),
        KEY platform_runs_design (design, submitted_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: 阶段 5：运行记录补充"该次实际生效"的执行环境。
#:
#: 只新增可空列：旧记录读到 ``None``，详情不展示、也不用当前全局配置补值。
#: 记录内容由 runner 在真实装配沙箱后采集（档位、cpus/memory/pids/timeout、
#: 仿真器与版本、镜像标签、执行位置）。
PLATFORM_RUN_ENVIRONMENT_DDL: tuple[str, ...] = (
    """
    ALTER TABLE `platform_runs`
        ADD COLUMN environment_json MEDIUMTEXT NULL AFTER isolation_json
    """,
)

#: 阶段 7：设置中心的服务端设置（租户级与个人级共用一张表）。
#:
#: * ``owner`` 为空串表示租户级设置，否则是该主体的个人设置（“我的连接”）；
#: * 敏感值只落 ``secret_token``（AES-256-GCM，AAD 绑定租户/主体/键名），
#:   ``value_json`` 只存非敏感值；两列互斥由代码保证，读取时不一致即 fail-closed；
#: * ``secret_hint`` 只保存末四位遮罩，任何时候都不回显明文；
#: * ``revision`` 每次人工保存 +1，供审计与“是否被改过”的判断，不承担并发锁。
PLATFORM_SETTINGS_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `platform_settings` (
        tenant_id    VARCHAR(64) NOT NULL,
        owner        VARCHAR(128) NOT NULL DEFAULT '',
        setting_key  VARCHAR(120) NOT NULL,
        value_json   TEXT NULL,
        secret_token TEXT NULL,
        secret_hint  VARCHAR(64) NULL,
        is_secret    TINYINT(1) NOT NULL DEFAULT 0,
        revision     INT NOT NULL DEFAULT 1,
        updated_at   DATETIME(6) NOT NULL,
        updated_by   VARCHAR(128) NOT NULL DEFAULT '',
        PRIMARY KEY (tenant_id, owner, setting_key),
        KEY platform_settings_tenant (tenant_id, updated_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: 阶段 7：租户级模型提供方登记（数据库优先于 .env）。
#:
#: * ``provider_id`` 是租户内稳定标识，运行时由 ``CDA_LLM_PROVIDER`` 显式选中，
#:   为空则使用 ``is_default=1`` 的那一条；两者都没有时回落到 .env；
#: * ``base_url`` / ``model`` / ``api_key_token`` 三项一起生效，不与 .env 拼接；
#: * 密钥只落 ``api_key_token``（AAD 绑定 ``llm-provider/<租户>/<id>``），
#:   ``api_key_hint`` 只存末四位；
#: * 单默认由代码在事务内维护（MySQL 没有部分唯一索引）：切换默认时先把同租户
#:   其它行清零，再置位本行；
#: * ``enabled=0`` 的行保留配置但绝不参与解析，避免"停用"变成"删除"。
PLATFORM_LLM_PROVIDERS_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `platform_llm_providers` (
        tenant_id     VARCHAR(64) NOT NULL,
        provider_id   VARCHAR(64) NOT NULL,
        display_name  VARCHAR(120) NOT NULL DEFAULT '',
        base_url      VARCHAR(2048) NOT NULL,
        model         VARCHAR(200) NOT NULL,
        api_key_token TEXT NULL,
        api_key_hint  VARCHAR(64) NULL,
        enabled       TINYINT(1) NOT NULL DEFAULT 1,
        is_default    TINYINT(1) NOT NULL DEFAULT 0,
        revision      INT NOT NULL DEFAULT 1,
        updated_at    DATETIME(6) NOT NULL,
        updated_by    VARCHAR(128) NOT NULL DEFAULT '',
        PRIMARY KEY (tenant_id, provider_id),
        KEY platform_llm_providers_default (tenant_id, is_default)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: 设计管理两张表（阶段十三 P0-B）。字段口径：``docs/design-management-architecture.md`` §4.1。
#:
#: 没有外键：设计、revision、绑定行各自按 id 关联（与既有平台表一致）；
#: revision 只 INSERT，本仓对 revision 表不存在任何 UPDATE 语句。
PLATFORM_DESIGN_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `platform_designs` (
        design_id        CHAR(32) NOT NULL,
        scope_key        VARCHAR(191) NOT NULL,
        tenant_id        VARCHAR(64) NOT NULL,
        project_id       VARCHAR(64) NOT NULL,
        workspace_id     VARCHAR(64) NOT NULL,
        owner_subject    VARCHAR(191) NOT NULL,
        design_key       VARCHAR(160) NOT NULL,
        source           VARCHAR(16) NOT NULL,
        status           VARCHAR(16) NOT NULL,
        display_name     VARCHAR(200) NOT NULL,
        top_module       VARCHAR(128) NOT NULL,
        head_revision_id CHAR(32) NULL,
        head_seq         INT NOT NULL DEFAULT 0,
        draft_json       MEDIUMTEXT NULL,
        draft_checksum   CHAR(71) NULL,
        draft_version    INT NOT NULL DEFAULT 0,
        draft_updated_by VARCHAR(191) NULL,
        draft_updated_at DATETIME(6) NULL,
        created_by       VARCHAR(191) NOT NULL,
        created_at       DATETIME(6) NOT NULL,
        updated_at       DATETIME(6) NOT NULL,
        archived_at      DATETIME(6) NULL,
        PRIMARY KEY (design_id),
        UNIQUE KEY platform_designs_key (scope_key, design_key),
        KEY platform_designs_recent (scope_key, updated_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
    """
    CREATE TABLE IF NOT EXISTS `platform_design_revisions` (
        design_revision_id   CHAR(32) NOT NULL,
        scope_key            VARCHAR(191) NOT NULL,
        design_id            CHAR(32) NOT NULL,
        seq                  INT NOT NULL,
        parent_revision_id   CHAR(32) NULL,
        snapshot_hash        CHAR(71) NOT NULL,
        files_digest         CHAR(71) NOT NULL,
        manifest_ref_json    TEXT NOT NULL,
        design_config_hash   CHAR(71) NOT NULL,
        entry_file           VARCHAR(240) NOT NULL,
        top_module           VARCHAR(128) NOT NULL,
        verification_package VARCHAR(32) NOT NULL,
        file_count           INT NOT NULL,
        total_bytes          BIGINT NOT NULL,
        message              VARCHAR(500) NOT NULL DEFAULT '',
        created_by           VARCHAR(191) NOT NULL,
        created_at           DATETIME(6) NOT NULL,
        PRIMARY KEY (design_revision_id),
        UNIQUE KEY platform_revisions_seq (design_id, seq),
        UNIQUE KEY platform_revisions_snapshot (design_id, snapshot_hash),
        KEY platform_revisions_scope (scope_key, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: Run → 设计 revision 的绑定行（阶段十三 P0-C）。字段口径：``docs/run-design-binding-design.md`` §2/§3
#: 与 ``docs/design-management-architecture.md`` §4.1。
#:
#: * PK 是 ``run_id``：一个 run 绑定且只绑定一个 revision（不变量 1）；
#: * **没有** ``UNIQUE(design_revision_id)``：同一 revision 可建 N 个 run（不变量 4）；
#: * 只有 INSERT 路径：绑定是事前承诺，事后只能新建 run，不能改写（不变量 6/9）；
#: * ``inputs_json`` 存逐文件 ArtifactRef 的八字段投影，使绑定行脱离其他表也能自证；
#: * ``run_overrides_json`` 存 ``RunConfigOverrides.payload()`` 的规范形式：
#:   ``binding_checksum`` 覆盖它，不存就无法在 Worker 侧复算（文档 §2.1/§4 L2）；
#: * ``toolchain_json`` 只是 ``run_overrides.toolchain`` 的查询投影，不是第二权威。
PLATFORM_BINDING_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `platform_run_design_bindings` (
        run_id             VARCHAR(64) NOT NULL,
        scope_key          VARCHAR(191) NOT NULL,
        design_id          CHAR(32) NOT NULL,
        design_revision_id CHAR(32) NOT NULL,
        snapshot_hash      CHAR(71) NOT NULL,
        design_config_hash CHAR(71) NOT NULL,
        manifest_ref_json  TEXT NOT NULL,
        entry_file         VARCHAR(240) NOT NULL,
        top_module         VARCHAR(128) NOT NULL,
        inputs_json        MEDIUMTEXT NOT NULL,
        run_overrides_json MEDIUMTEXT NOT NULL,
        toolchain_json     TEXT NOT NULL,
        config_hash        CHAR(71) NOT NULL,
        binding_checksum   CHAR(71) NOT NULL,
        created_by         VARCHAR(191) NOT NULL,
        created_at         DATETIME(6) NOT NULL,
        PRIMARY KEY (run_id),
        KEY platform_bindings_revision (design_revision_id, created_at),
        KEY platform_bindings_design (design_id, created_at),
        KEY platform_bindings_scope (scope_key, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: 派生文件索引（阶段十三 P2-A）。口径：``docs/design-provenance-and-revision-diff.md`` §4.4。
#:
#: * **权威仍是 revision manifest 的 ``files[]``**：本表只是"跨 revision 查 blob"的
#:   派生索引，任何时候都可以从 manifest 重建；
#: * 与 revision 行在同一事务写入：revision 落地而索引缺失不会发生；
#: * 只存 ``ArtifactRef`` 投影与四字段摘要，不复制正文；
#: * 重建允许覆盖/删除**本表**的行，绝不触碰 revision 行或 manifest。
PLATFORM_DESIGN_FILE_INDEX_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS `platform_design_files` (
        design_revision_id CHAR(32) NOT NULL,
        path               VARCHAR(240) NOT NULL,
        scope_key          VARCHAR(191) NOT NULL,
        design_id          CHAR(32) NOT NULL,
        seq                INT NOT NULL,
        role               VARCHAR(16) NOT NULL,
        file_digest        CHAR(71) NOT NULL,
        size_bytes         INT NOT NULL,
        artifact_json      TEXT NOT NULL,
        created_at         DATETIME(6) NOT NULL,
        PRIMARY KEY (design_revision_id, path),
        KEY platform_design_files_path (design_id, path, seq),
        KEY platform_design_files_digest (design_id, file_digest),
        KEY platform_design_files_scope (scope_key, seq)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin
    """,
)

#: 平台库迁移清单：顺序执行，checksum 与库内记录不一致时拒绝重放。
#: 只能追加新迁移，已应用的 base/phase4/phase5/phase13 一旦改动即校验失败。
LEGACY_PLATFORM_MIGRATIONS: tuple[Migration, ...] = (
    Migration("base", DDL),
    Migration("phase4_platform_runs", PLATFORM_RUNS_DDL),
    Migration("phase5_run_environment", PLATFORM_RUN_ENVIRONMENT_DDL),
    Migration("phase7_settings", PLATFORM_SETTINGS_DDL),
    Migration("phase7_llm_providers", PLATFORM_LLM_PROVIDERS_DDL),
    Migration("phase13_design_management", PLATFORM_DESIGN_DDL),
    Migration("phase13_run_design_bindings", PLATFORM_BINDING_DDL),
    Migration("phase13_design_file_index", PLATFORM_DESIGN_FILE_INDEX_DDL),
    Migration("design_collaboration_v1", (
        """CREATE TABLE IF NOT EXISTS `design_checkouts` (
            scope_key VARCHAR(255) NOT NULL, design_id VARCHAR(64) NOT NULL,
            holder VARCHAR(191), fence BIGINT NOT NULL, expires_at DATETIME(6), lease_id CHAR(32) NOT NULL,
            PRIMARY KEY(scope_key,design_id), KEY checkout_holder(scope_key,holder)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
        """CREATE TABLE IF NOT EXISTS `design_review_issues` (
            scope_key VARCHAR(255) NOT NULL, design_id VARCHAR(64) NOT NULL,
            issue_id CHAR(32) NOT NULL, version BIGINT NOT NULL, document_json LONGTEXT NOT NULL,
            updated_at DATETIME(6) NOT NULL, PRIMARY KEY(scope_key,design_id,issue_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
        """CREATE TABLE IF NOT EXISTS `design_review_events` (
            issue_id CHAR(32) NOT NULL, version BIGINT NOT NULL, actor VARCHAR(191) NOT NULL,
            event_json LONGTEXT NOT NULL, created_at DATETIME(6) NOT NULL,
            PRIMARY KEY(issue_id,version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
        """CREATE TABLE IF NOT EXISTS `project_export_policy` (
            tenant_id VARCHAR(24) NOT NULL, project_id VARCHAR(24) NOT NULL,
            PRIMARY KEY(tenant_id,project_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    )),
    Migration("project_retention", (
        """CREATE TABLE IF NOT EXISTS `platform_project_retention` (
            tenant_id VARCHAR(24) NOT NULL, project_id VARCHAR(24) NOT NULL,
            state VARCHAR(16) NOT NULL, revision BIGINT NOT NULL,
            changed_at DATETIME(6) NOT NULL, PRIMARY KEY (tenant_id,project_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
        """CREATE TABLE IF NOT EXISTS `platform_project_transitions` (
            tenant_id VARCHAR(24) NOT NULL, project_id VARCHAR(24) NOT NULL,
            revision BIGINT NOT NULL, state VARCHAR(16) NOT NULL, actor VARCHAR(191) NOT NULL,
            changed_at DATETIME(6) NOT NULL, PRIMARY KEY (tenant_id,project_id,revision)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    )), 
)
PLATFORM_MIGRATIONS = (*LEGACY_PLATFORM_MIGRATIONS, *UNIFIED_MIGRATIONS, *IDENTITY_MIGRATIONS, *MODEL_MIGRATIONS, *PROVISION_MIGRATIONS)


@dataclass(frozen=True)
class PlatformSettings:
    """平台数据库配置；与 Artifact 索引共用同一 profile 的连接参数。"""

    host: str
    user: str
    password: str
    database: str
    port: int = 3306
    profile: DatabaseProfile = DatabaseProfile.MAIN

    @classmethod
    def from_env(
        cls,
        env: Mapping[str, str] | None = None,
        *,
        profile: DatabaseProfile | str | None = None,
    ) -> PlatformSettings | None:
        credentials = credentials_from_env(env, profile=profile)
        if credentials is None:
            return None
        return cls(
            host=credentials.host,
            user=credentials.user,
            password=credentials.password,
            database=credentials.database,
            port=credentials.port,
            profile=credentials.profile,
        )

    @property
    def ddl_allowed(self) -> bool:
        """销毁性 DDL 是否可能被允许：只有 test/scratch 或显式生产开关。"""

        return self.profile is not DatabaseProfile.MAIN

    def describe(self) -> dict[str, Any]:
        return {
            "backend": "mysql",
            "scope": "platform",
            "profile": self.profile.value,
            "host": self.host,
            "port": self.port,
            "database": self.database,
            "user": self.user,
            "password_set": bool(self.password),
        }


@dataclass(frozen=True)
class TenantRow:
    tenant_id: str
    display_name: str


@dataclass(frozen=True)
class ProjectRow:
    tenant_id: str
    project_id: str
    display_name: str


@dataclass(frozen=True)
class WorkspaceRow:
    tenant_id: str
    project_id: str
    workspace_id: str
    owner_subject: str
    visibility: str
    display_name: str


class PlatformDatabase:
    """平台库连接与 DDL；每次操作独立连接。"""

    def __init__(self, settings: PlatformSettings) -> None:
        self._settings = settings
        self._schema_ready = False

    @property
    def settings(self) -> PlatformSettings:
        return self._settings

    # ------------------------------------------------------------------ 连接

    def _connect(self, *, autocommit: bool) -> pymysql.connections.Connection:
        try:
            return pymysql.connect(
                host=self._settings.host,
                port=self._settings.port,
                user=self._settings.user,
                password=self._settings.password,
                database=self._settings.database,
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=autocommit,
                connect_timeout=5,
                read_timeout=30,
                write_timeout=30,
                init_command="SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED",
            )
        except Exception as exc:  # noqa: BLE001 - 连接失败统一为存储错误
            raise StorageBackendError(
                "连接平台数据库失败",
                host=self._settings.host,
                port=self._settings.port,
                database=self._settings.database,
                error=str(exc),
            ) from exc

    @contextmanager
    def connection(self, *, autocommit: bool = False) -> Iterator[pymysql.connections.Connection]:
        """单位工作连接：正常退出自动提交，异常回滚。

        阶段 2 验收发现：此前 ``connection()`` 只关闭连接，块内写入（会话、成员
        关系、令牌）会被服务器回滚，属于静默丢数据；这里按"块即事务"补齐。
        需要多条语句原子执行或显式 ``SELECT ... FOR UPDATE`` 时仍用
        :meth:`transaction`。
        """

        conn = self._connect(autocommit=autocommit)
        try:
            yield conn
            if not autocommit:
                conn.commit()
        except BaseException:
            if not autocommit:
                # 连接已断开时回滚无意义，保留原始异常。
                with suppress(pymysql.MySQLError):
                    conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[pymysql.connections.Connection]:
        """显式事务：成功 commit，任何异常 rollback。"""

        conn = self._connect(autocommit=False)
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------------ schema

    def ensure_schema(self) -> None:
        """只读校验迁移标记与版本号；缺表/缺标记一律拒绝启动。"""

        if self._schema_ready:
            return
        try:
            with self.connection(autocommit=True) as conn:
                verify_migrations(conn, LEGACY_PLATFORM_MIGRATIONS, scope="平台库")
                with conn.cursor() as cursor:
                    cursor.execute(f"SELECT version FROM `{SCHEMA_TABLE}` LIMIT 1")
                    row = cursor.fetchone()
                actual = None if row is None else int(row["version"])
                if actual != SCHEMA_VERSION:
                    raise ConfigurationError(
                        "平台数据库 schema 版本不匹配，拒绝自动升级",
                        expected=SCHEMA_VERSION,
                        actual=actual,
                        hint=MIGRATION_HINT,
                    )
        except (StorageBackendError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("校验平台数据库 schema 失败", error=str(exc)) from exc
        self._schema_ready = True

    def apply_schema(self, *, allow_production: bool = False) -> tuple[str, ...]:
        """执行缺失的迁移并写标记；只有迁移命令调用，受库名守卫约束。"""

        require_disposable(
            self._settings.database,
            profile=self._settings.profile,
            allow_production=allow_production,
        )
        try:
            with self.connection(autocommit=True) as conn:
                performed = apply_migrations(conn, LEGACY_PLATFORM_MIGRATIONS)
                with conn.cursor() as cursor:
                    cursor.execute(f"SELECT version FROM `{SCHEMA_TABLE}` LIMIT 1")
                    row = cursor.fetchone()
                    if row is None:
                        cursor.execute(
                            f"INSERT INTO `{SCHEMA_TABLE}` (version) VALUES (%s)",
                            (SCHEMA_VERSION,),
                        )
                    elif int(row["version"]) != SCHEMA_VERSION:
                        raise ConfigurationError(
                            "平台数据库 schema 版本不匹配，拒绝自动升级",
                            expected=SCHEMA_VERSION,
                            actual=int(row["version"]),
                        )
        except (StorageBackendError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("迁移平台数据库失败", error=str(exc)) from exc
        self._schema_ready = False
        identity_performed = self.apply_identity_schema(allow_production=allow_production)
        return (*performed, *identity_performed)

    def apply_identity_schema(self, *, allow_production: bool = False) -> tuple[str, ...]:
        """身份域独立检查点，复用声明式引擎并保留生产迁移守卫。"""
        from app.persistence.identity_schema import IDENTITY_STEP_LAYOUT
        from app.persistence.reentrant_migrations import apply_checked_migrations
        require_disposable(self.settings.database, profile=self.settings.profile, allow_production=allow_production)
        self.ensure_schema()
        with self.connection(autocommit=True) as conn:
            return apply_checked_migrations(conn, (*IDENTITY_MIGRATIONS, *MODEL_MIGRATIONS, *PROVISION_MIGRATIONS), step_layout=IDENTITY_STEP_LAYOUT,
                                            recognized=PLATFORM_MIGRATIONS)

    def ensure_unified_schema(self) -> None:
        """只读校验统一迁移是否就绪；**不做目标库授权**。

        本方法不执行任何 DDL：它只核对迁移标记与版本号，不一致一律拒绝启动
        （见 :meth:`ensure_schema` 的“拒绝自动升级”）。因此不需要、也不应该拿
        执行侧的库名门禁卡它。

        目标库限制（专用 scratch / 显式授权 test）属于**执行**侧的隔离要求，
        由 ``apply_unified_schema`` 与 ``require_unified_scratch_configuration``
        负责。IDE 数据管理（项目元数据/设计草稿/版本账本）只需要 schema 存在，
        不应该因为没配执行镜像而整体不可用（b21c4c8）。

        历史提醒：这里原来有个 ``allow_test: bool = False`` 形参，但实现并不读它，
        调用方传 ``allow_test=True`` 看起来像在授权、实际什么卡都没放——已删除。
        需要授权就调 ``apply_unified_schema(allow_test=...)``。
        """
        self.ensure_schema()
        with self.connection(autocommit=True) as conn:
            verify_migrations(conn, (*LEGACY_PLATFORM_MIGRATIONS, *UNIFIED_MIGRATIONS, *IDENTITY_MIGRATIONS), scope="统一执行")

    def apply_unified_schema(self, *, allow_test: bool = False) -> tuple[str, ...]:
        """追加可重入的统一 DDL；test 必须由显式迁移命令授权。"""
        require_unified_schema_target(
            self.settings.database,
            profile=self.settings.profile,
            allow_test=allow_test,
        )
        self.ensure_schema()
        try:
            with self.connection(autocommit=True) as conn, conn.cursor() as cursor:
                cursor.execute("SELECT GET_LOCK(%s, 0) AS acquired",
                               (f"unified-ddl:{self.settings.database}",))
                if cursor.fetchone()["acquired"] != 1:
                    raise ConfigurationError("已有统一迁移正在执行")
                performed = apply_migrations(conn, (*LEGACY_PLATFORM_MIGRATIONS, *UNIFIED_MIGRATIONS))
                from app.persistence.identity_schema import IDENTITY_STEP_LAYOUT
                from app.persistence.reentrant_migrations import apply_checked_migrations
                identity_performed = apply_checked_migrations(conn, (*IDENTITY_MIGRATIONS, *MODEL_MIGRATIONS, *PROVISION_MIGRATIONS), step_layout=IDENTITY_STEP_LAYOUT,
                                                             recognized=PLATFORM_MIGRATIONS)
                performed = (*performed, *identity_performed)
                verify_migrations(conn, PLATFORM_MIGRATIONS, scope="统一执行")
                return performed
        except pymysql.MySQLError as exc:
            raise StorageBackendError("统一 DDL 未完整应用，可在专用离线库重放",
                                      mysql_error=exc.args[0]) from exc

    def require_legacy_revision_writable(self, conn: pymysql.connections.Connection) -> None:
        """专用 scratch 开始统一迁移后，旧 Revision/head 与旧索引只读。"""
        if not self.settings.database.startswith("cda_unified_scratch_"):
            return
        marker = self.fetch_one(conn, f"SELECT migration FROM `{MIGRATIONS_TABLE}` WHERE migration=%s",
                                (UNIFIED_MIGRATIONS[0].name,))
        if marker is not None:
            raise ConfigurationError("统一账本已准备，旧 Revision 和旧索引只读")

    def reset_schema(self) -> None:
        """只删除迁移清单管理的平台表；main 一律拒绝，且不提供 force。

        未知表不会被触碰。调用方可在校验通过后重新执行 ``apply_schema``。
        """

        require_disposable_name(
            self._settings.database, profile=self._settings.profile, kind="数据库"
        )
        if self.settings.database.startswith("cda_unified_scratch_"):
            raise ConfigurationError("统一执行 scratch 库保留演练证据，不提供重置")
        managed = list(
            dict.fromkeys(
                table
                for migration in LEGACY_PLATFORM_MIGRATIONS
                for table in migration.tables
            )
        )
        try:
            with self.connection(autocommit=True) as conn:
                if self.settings.profile is DatabaseProfile.TEST:
                    existing_tables = table_names(conn)
                    unified_tables = {
                        table
                        for migration in UNIFIED_MIGRATIONS
                        for table in migration.tables
                    }
                    marker_exists = False
                    if MIGRATIONS_TABLE in existing_tables:
                        marker_exists = self.fetch_one(
                            conn,
                            f"SELECT migration FROM `{MIGRATIONS_TABLE}` WHERE migration=%s",
                            (UNIFIED_MIGRATIONS[0].name,),
                        ) is not None
                    if unified_tables.intersection(existing_tables) or marker_exists:
                        raise ConfigurationError(
                            "统一 schema 已应用，test 库保留历史证据，不提供重置"
                        )
                with conn.cursor() as cursor:
                    cursor.execute("SET FOREIGN_KEY_CHECKS=0")
                    try:
                        for table in reversed(managed):
                            cursor.execute(f"DROP TABLE IF EXISTS `{table}`")
                        cursor.execute(f"DROP TABLE IF EXISTS `{MIGRATIONS_TABLE}`")
                    finally:
                        cursor.execute("SET FOREIGN_KEY_CHECKS=1")
        except (StorageBackendError, ConfigurationError):
            raise
        except Exception as exc:  # noqa: BLE001
            raise StorageBackendError("重置平台数据库失败", error=str(exc)) from exc
        self._schema_ready = False

    # ------------------------------------------------------------------ 查询

    def execute(
        self, conn: pymysql.connections.Connection, sql: str, params: Sequence[Any] = ()
    ) -> int:
        try:
            with conn.cursor() as cursor:
                return int(cursor.execute(sql, tuple(params)))
        except pymysql.MySQLError as exc:
            raise StorageBackendError("平台数据库写入失败", error=str(exc)) from exc

    def fetch_one(
        self, conn: pymysql.connections.Connection, sql: str, params: Sequence[Any] = ()
    ) -> dict[str, Any] | None:
        try:
            with conn.cursor() as cursor:
                cursor.execute(sql, tuple(params))
                return cursor.fetchone()
        except pymysql.MySQLError as exc:
            raise StorageBackendError("平台数据库查询失败", error=str(exc)) from exc

    def fetch_all(
        self, conn: pymysql.connections.Connection, sql: str, params: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        try:
            with conn.cursor() as cursor:
                cursor.execute(sql, tuple(params))
                return list(cursor.fetchall())
        except pymysql.MySQLError as exc:
            raise StorageBackendError("平台数据库查询失败", error=str(exc)) from exc


__all__ = [
    "DDL",
    "PLATFORM_BINDING_DDL",
    "PLATFORM_DESIGN_DDL",
    "PLATFORM_DESIGN_FILE_INDEX_DDL",
    "PLATFORM_LLM_PROVIDERS_DDL",
    "PLATFORM_MIGRATIONS",
    "PLATFORM_RUNS_DDL",
    "PLATFORM_RUN_ENVIRONMENT_DDL",
    "PLATFORM_SETTINGS_DDL",
    "PlatformDatabase",
    "PlatformSettings",
    "ProjectRow",
    "SCHEMA_VERSION",
    "SCOPE_KEY_LENGTH",
    "TenantRow",
    "WorkspaceRow",
]
