"""统一执行专用的追加迁移；既有部署不隐式应用或读取这些表。"""

from app.persistence.asset_schema import ASSET_MIGRATIONS, REGION_PROPOSAL_MIGRATION
from app.persistence.debug_execution_schema import DEBUG_EXECUTION_MIGRATIONS
from app.persistence.debug_lineage_schema import DEBUG_LINEAGE_MIGRATIONS
from app.persistence.execution_infra_schema import EXECUTION_INFRA_MIGRATIONS
from app.persistence.execution_schema import EXECUTION_MIGRATIONS
from app.persistence.input_pin_schema import PIN_MIGRATIONS
from app.persistence.implementation_preferences import MIGRATION as IMPLEMENTATION_DEFAULTS_MIGRATION
from app.persistence.orfs_experiment_schema import ORFS_EXPERIMENT_MIGRATIONS
from app.persistence.orfs_run_schema import ORFS_RUN_MIGRATIONS
from app.persistence.physical_optimization_schema import PHYSICAL_OPTIMIZATION_MIGRATIONS
from app.persistence.profiles_schema import PROFILE_MIGRATIONS
from app.persistence.remote_publication_schema import REMOTE_PUBLICATION_MIGRATIONS
from app.persistence.schema import Migration
from app.persistence.workflow_schema import WORKFLOW_MIGRATIONS

_INNODB = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"

UNIFIED_MIGRATIONS = (
    Migration("unified_01_revision_ledger", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_revisions (
            design_revision_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            design_id CHAR(32) NOT NULL,
            seq INT NOT NULL,
            parent_revision_id CHAR(32) NULL,
            snapshot_hash CHAR(71) NOT NULL,
            files_digest CHAR(71) NOT NULL,
            manifest_ref_json TEXT NOT NULL,
            design_config_hash CHAR(71) NOT NULL,
            entry_file VARCHAR(240) NOT NULL,
            top_module VARCHAR(128) NOT NULL,
            verification_package VARCHAR(32) NOT NULL,
            file_count INT NOT NULL,
            total_bytes BIGINT NOT NULL,
            message VARCHAR(500) NOT NULL DEFAULT '',
            created_by VARCHAR(191) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            restored_from CHAR(32) NULL,
            operation_kind VARCHAR(16) NOT NULL,
            operation_key VARCHAR(128) NOT NULL,
            operation_checksum CHAR(71) NOT NULL,
            manifest_identity_required BOOLEAN NOT NULL,
            PRIMARY KEY (design_revision_id),
            UNIQUE KEY unified_revision_seq (design_id, seq),
            UNIQUE KEY unified_revision_operation (design_id, operation_kind, operation_key),
            KEY unified_revision_content (scope_key, design_id, snapshot_hash, seq)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_design_heads (
            design_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            head_revision_id CHAR(32) NOT NULL,
            head_seq INT NOT NULL,
            PRIMARY KEY (design_id),
            KEY unified_heads_scope (scope_key, design_id)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_design_files (
            design_revision_id CHAR(32) NOT NULL,
            path VARCHAR(240) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            design_id CHAR(32) NOT NULL,
            seq INT NOT NULL,
            role VARCHAR(16) NOT NULL,
            file_digest CHAR(71) NOT NULL,
            size_bytes INT NOT NULL,
            artifact_json TEXT NOT NULL,
            created_at DATETIME(6) NOT NULL,
            PRIMARY KEY (design_revision_id, path),
            KEY unified_file_path (scope_key, design_id, path, seq),
            KEY unified_file_digest (scope_key, design_id, file_digest, seq)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_checkpoints (
            checkpoint VARCHAR(64) NOT NULL,
            inventory_sha256 CHAR(64) NOT NULL,
            completed_at DATETIME(6) NOT NULL,
            PRIMARY KEY (checkpoint)
        ) {_INNODB}
        """,
    )),
    Migration("unified_02_runs", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_workflows (
            workflow_id VARCHAR(64) NOT NULL,
            version INT NOT NULL,
            workflow_sha256 CHAR(71) NOT NULL,
            definition_json MEDIUMTEXT NOT NULL,
            PRIMARY KEY (workflow_id, version)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_runs (
            run_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            scope_json TEXT NOT NULL,
            design_id CHAR(32) NOT NULL,
            design_revision_id CHAR(32) NOT NULL,
            snapshot_hash CHAR(71) NOT NULL,
            binding_checksum CHAR(71) NOT NULL,
            workflow_id VARCHAR(64) NOT NULL,
            workflow_version INT NOT NULL,
            workflow_sha256 CHAR(71) NOT NULL,
            runtime_profile VARCHAR(64) NOT NULL,
            runtime_profile_version INT NOT NULL,
            configuration_json MEDIUMTEXT NOT NULL,
            approved_toolchain_json TEXT NOT NULL,
            requested_resources_json TEXT NOT NULL,
            approved_resources_json TEXT NOT NULL,
            actor VARCHAR(191) NOT NULL,
            request_sha256 CHAR(71) NOT NULL,
            idempotency_key_sha256 CHAR(71) NOT NULL,
            state VARCHAR(24) NOT NULL,
            cancel_requested_at DATETIME(6) NULL,
            manifest_ref_json TEXT NULL,
            generation BIGINT NOT NULL DEFAULT 0,
            created_at DATETIME(6) NOT NULL,
            finished_at DATETIME(6) NULL,
            PRIMARY KEY (run_id),
            UNIQUE KEY unified_run_request (scope_key, actor, idempotency_key_sha256),
            KEY unified_run_recent (scope_key, created_at, run_id),
            KEY unified_run_revision (scope_key, design_revision_id, created_at)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_stages (
            run_id CHAR(32) NOT NULL,
            stage_id VARCHAR(64) NOT NULL,
            position INT NOT NULL,
            stage_kind VARCHAR(32) NOT NULL,
            state VARCHAR(32) NOT NULL,
            reason VARCHAR(200) NULL,
            PRIMARY KEY (run_id, stage_id),
            UNIQUE KEY unified_stage_position (run_id, position)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_stage_edges (
            run_id CHAR(32) NOT NULL,
            upstream_id VARCHAR(64) NOT NULL,
            downstream_id VARCHAR(64) NOT NULL,
            output_name VARCHAR(128) NOT NULL,
            input_name VARCHAR(128) NOT NULL,
            required BOOLEAN NOT NULL,
            PRIMARY KEY (run_id, downstream_id, input_name),
            KEY unified_edge_outgoing (run_id, upstream_id)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_stage_jobs (
            run_id CHAR(32) NOT NULL,
            stage_id VARCHAR(64) NOT NULL,
            job_id CHAR(32) NOT NULL,
            PRIMARY KEY (run_id, stage_id),
            UNIQUE KEY unified_stage_job (job_id)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_history (
            source VARCHAR(24) NOT NULL,
            legacy_id VARCHAR(128) NOT NULL,
            scope_key VARCHAR(191) NULL,
            scope_evidence_json MEDIUMTEXT NULL,
            classification VARCHAR(32) NOT NULL,
            legacy_state VARCHAR(48) NOT NULL,
            design_revision_id CHAR(32) NULL,
            snapshot_hash CHAR(71) NULL,
            report_ref_json TEXT NULL,
            evidence_json MEDIUMTEXT NOT NULL,
            source_sha256 CHAR(71) NOT NULL,
            PRIMARY KEY (source, legacy_id),
            KEY unified_history_scope (scope_key, legacy_id)
        ) {_INNODB}
        """,
    )),
    Migration("unified_03_dispatch_outbox", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_dispatch (
            run_id CHAR(32) NOT NULL,
            stage_id VARCHAR(64) NOT NULL,
            job_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            state VARCHAR(16) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            dispatched_at DATETIME(6) NULL,
            PRIMARY KEY (run_id, stage_id),
            UNIQUE KEY unified_dispatch_job (job_id),
            KEY unified_pending_dispatch (state, created_at, run_id, stage_id)
        ) {_INNODB}
        """,
    )),
    Migration("unified_04_worker_authority", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_worker_sessions (
            scope_key VARCHAR(191) NOT NULL,
            worker_id VARCHAR(64) NOT NULL,
            host_id VARCHAR(64) NOT NULL,
            session_id CHAR(32) NOT NULL,
            expires_at DATETIME(6) NOT NULL,
            PRIMARY KEY (scope_key, worker_id),
            UNIQUE KEY unified_session_id (session_id)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_attempt_leases (
            attempt_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            run_id CHAR(32) NOT NULL,
            job_id CHAR(32) NOT NULL,
            fencing_token BIGINT NOT NULL,
            session_id CHAR(32) NOT NULL,
            expires_at DATETIME(6) NOT NULL,
            deadline_at DATETIME(6) NOT NULL,
            revoked_at DATETIME(6) NULL,
            PRIMARY KEY (attempt_id),
            UNIQUE KEY unified_attempt_fence (job_id, fencing_token),
            KEY unified_attempt_session (session_id, expires_at),
            KEY unified_attempt_expiry (revoked_at, expires_at)
        ) {_INNODB}
        """,
    )),
    Migration("unified_05_evidence_staging", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_staged_artifacts (
            attempt_id CHAR(32) NOT NULL,
            name VARCHAR(128) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            run_id CHAR(32) NOT NULL,
            job_id CHAR(32) NOT NULL,
            fencing_token BIGINT NOT NULL,
            object_key VARCHAR(512) NOT NULL,
            ref_json TEXT NOT NULL,
            registered_at DATETIME(6) NOT NULL,
            PRIMARY KEY (attempt_id, name),
            UNIQUE KEY unified_staged_object (object_key),
            KEY unified_staged_run (scope_key, run_id, job_id, fencing_token)
        ) {_INNODB}
        """,
    )),
    Migration("unified_06_stage_publication", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_stage_publications (
            attempt_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            run_id CHAR(32) NOT NULL,
            stage_id VARCHAR(64) NOT NULL,
            job_id CHAR(32) NOT NULL,
            fencing_token BIGINT NOT NULL,
            session_id CHAR(32) NOT NULL,
            snapshot_hash CHAR(71) NOT NULL,
            container_execution_id CHAR(32) NOT NULL,
            publication_json MEDIUMTEXT NOT NULL,
            published_at DATETIME(6) NOT NULL,
            PRIMARY KEY (attempt_id),
            UNIQUE KEY unified_stage_publication_fence (job_id, fencing_token),
            UNIQUE KEY unified_stage_publication_container (container_execution_id),
            KEY unified_stage_publication_run (scope_key, run_id, stage_id)
        ) {_INNODB}
        """,
    )),
    Migration("unified_07_tool_execution", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_tool_executions (
            attempt_id CHAR(32) NOT NULL,
            ordinal SMALLINT UNSIGNED NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            run_id CHAR(32) NOT NULL,
            job_id CHAR(32) NOT NULL,
            fencing_token BIGINT NOT NULL,
            session_id CHAR(32) NOT NULL,
            worker_id VARCHAR(128) NOT NULL,
            container_execution_id CHAR(32) NOT NULL,
            command_key VARCHAR(64) NOT NULL,
            image_id VARCHAR(128) NOT NULL,
            trace_sha256 CHAR(71) NOT NULL,
            call_json MEDIUMTEXT NOT NULL,
            PRIMARY KEY (attempt_id, ordinal),
            KEY unified_tool_execution_run (scope_key, run_id, job_id)
        ) {_INNODB}
        """,
    )),
    Migration("unified_08_terminal_manifests", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_run_manifests (
            run_id CHAR(32) NOT NULL,
            generation BIGINT NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            state VARCHAR(24) NOT NULL,
            ref_json TEXT NOT NULL,
            published_at DATETIME(6) NOT NULL,
            PRIMARY KEY (run_id, generation),
            KEY unified_manifest_scope (scope_key, run_id, generation)
        ) {_INNODB}
        """,
    )),
    Migration("unified_09_regression", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_suites (
            scope_key VARCHAR(191) NOT NULL,
            owner_subject VARCHAR(191) NOT NULL,
            suite_id VARCHAR(64) NOT NULL,
            version INT NOT NULL,
            suite_sha256 CHAR(71) NOT NULL,
            created_by VARCHAR(191) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            PRIMARY KEY (scope_key, owner_subject, suite_id, version)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_cases (
            scope_key VARCHAR(191) NOT NULL,
            owner_subject VARCHAR(191) NOT NULL,
            suite_id VARCHAR(64) NOT NULL,
            suite_version INT NOT NULL,
            case_id VARCHAR(64) NOT NULL,
            case_json TEXT NOT NULL,
            PRIMARY KEY (scope_key, owner_subject, suite_id, suite_version, case_id),
            CONSTRAINT unified_reg_case_suite FOREIGN KEY (scope_key, owner_subject, suite_id, suite_version)
                REFERENCES platform_unified_regression_suites (scope_key, owner_subject, suite_id, version)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_batches (
            batch_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            owner_subject VARCHAR(191) NOT NULL,
            suite_id VARCHAR(64) NOT NULL,
            suite_version INT NOT NULL,
            suite_sha256 CHAR(71) NOT NULL,
            actor VARCHAR(191) NOT NULL,
            idempotency_sha256 CHAR(71) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            PRIMARY KEY (batch_id),
            UNIQUE KEY unified_reg_batch_request (scope_key, owner_subject, actor, idempotency_sha256),
            UNIQUE KEY unified_reg_batch_scope (scope_key, owner_subject, batch_id),
            CONSTRAINT unified_reg_batch_suite FOREIGN KEY (scope_key, owner_subject, suite_id, suite_version)
                REFERENCES platform_unified_regression_suites (scope_key, owner_subject, suite_id, version)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_members (
            batch_id CHAR(32) NOT NULL,
            case_id VARCHAR(64) NOT NULL,
            run_id CHAR(32) NOT NULL,
            PRIMARY KEY (batch_id, case_id),
            UNIQUE KEY unified_reg_member_run (run_id),
            UNIQUE KEY unified_reg_member_identity (batch_id, case_id, run_id),
            CONSTRAINT unified_reg_member_batch FOREIGN KEY (batch_id)
                REFERENCES platform_unified_regression_batches (batch_id),
            CONSTRAINT unified_reg_member_run_fk FOREIGN KEY (run_id) REFERENCES platform_unified_runs (run_id)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_results (
            batch_id CHAR(32) NOT NULL,
            case_id VARCHAR(64) NOT NULL,
            run_id CHAR(32) NOT NULL,
            manifest_version BIGINT NOT NULL,
            manifest_sha256 CHAR(71) NOT NULL,
            evidence_sha256 CHAR(71) NOT NULL,
            evidence_json MEDIUMTEXT NOT NULL,
            recorded_at DATETIME(6) NOT NULL,
            PRIMARY KEY (batch_id, case_id, manifest_version),
            CONSTRAINT unified_reg_result_member FOREIGN KEY (batch_id, case_id, run_id)
                REFERENCES platform_unified_regression_members (batch_id, case_id, run_id),
            CONSTRAINT unified_reg_result_manifest FOREIGN KEY (run_id, manifest_version)
                REFERENCES platform_unified_run_manifests (run_id, generation)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_baselines (
            scope_key VARCHAR(191) NOT NULL,
            owner_subject VARCHAR(191) NOT NULL,
            baseline_id VARCHAR(64) NOT NULL,
            version INT NOT NULL,
            batch_id CHAR(32) NOT NULL,
            selection_json MEDIUMTEXT NOT NULL,
            selection_sha256 CHAR(71) NOT NULL,
            created_by VARCHAR(191) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            PRIMARY KEY (scope_key, owner_subject, baseline_id, version),
            CONSTRAINT unified_reg_baseline_batch FOREIGN KEY (scope_key, owner_subject, batch_id)
                REFERENCES platform_unified_regression_batches (scope_key, owner_subject, batch_id)
        ) {_INNODB}
        """,
    )),
    Migration("unified_10_regression_comparisons", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_unified_regression_comparisons (
            scope_key VARCHAR(191) NOT NULL,
            owner_subject VARCHAR(191) NOT NULL,
            comparison_sha256 CHAR(71) NOT NULL,
            baseline_id VARCHAR(64) NOT NULL,
            baseline_version INT NOT NULL,
            batch_id CHAR(32) NOT NULL,
            case_id VARCHAR(64) NOT NULL,
            manifest_version BIGINT NOT NULL,
            decision_json MEDIUMTEXT NOT NULL,
            actor VARCHAR(191) NOT NULL,
            recorded_at DATETIME(6) NOT NULL,
            PRIMARY KEY (scope_key, owner_subject, comparison_sha256),
            CONSTRAINT unified_reg_comparison_base FOREIGN KEY (scope_key, owner_subject, baseline_id, baseline_version)
                REFERENCES platform_unified_regression_baselines (scope_key, owner_subject, baseline_id, version),
            CONSTRAINT unified_reg_comparison_result FOREIGN KEY (batch_id, case_id, manifest_version)
                REFERENCES platform_unified_regression_results (batch_id, case_id, manifest_version)
        ) {_INNODB}
        """,
    )),
    Migration("unified_11_verification_tasks", (
        f"""
        CREATE TABLE IF NOT EXISTS platform_verification_tasks (
            task_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            scope_json TEXT NOT NULL,
            design_id CHAR(32) NOT NULL,
            task_key VARCHAR(64) NOT NULL,
            name VARCHAR(128) NOT NULL,
            description VARCHAR(2000) NOT NULL DEFAULT '',
            status VARCHAR(16) NOT NULL,
            version INT NOT NULL,
            checksum CHAR(71) NOT NULL,
            created_by VARCHAR(191) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            updated_by VARCHAR(191) NOT NULL,
            updated_at DATETIME(6) NOT NULL,
            PRIMARY KEY (task_id),
            UNIQUE KEY verification_task_key (scope_key, design_id, task_key),
            KEY verification_task_recent (scope_key, design_id, updated_at, task_id)
        ) {_INNODB}
        """,
        f"""
        CREATE TABLE IF NOT EXISTS platform_verification_plan_versions (
            plan_version_id CHAR(32) NOT NULL,
            task_id CHAR(32) NOT NULL,
            scope_key VARCHAR(191) NOT NULL,
            design_id CHAR(32) NOT NULL,
            version INT NOT NULL,
            body_json MEDIUMTEXT NOT NULL,
            checksum CHAR(71) NOT NULL,
            message VARCHAR(500) NOT NULL DEFAULT '',
            created_by VARCHAR(191) NOT NULL,
            created_at DATETIME(6) NOT NULL,
            PRIMARY KEY (plan_version_id),
            UNIQUE KEY verification_plan_version (task_id, version),
            UNIQUE KEY verification_plan_content (task_id, checksum),
            KEY verification_plan_scope (scope_key, design_id, task_id, version),
            CONSTRAINT verification_plan_task FOREIGN KEY (task_id)
                REFERENCES platform_verification_tasks (task_id)
        ) {_INNODB}
        """,
        """
        ALTER TABLE platform_unified_runs
            ADD COLUMN verification_task_id CHAR(32) NULL,
            ADD COLUMN verification_plan_version_id CHAR(32) NULL,
            ADD COLUMN verification_plan_version INT NULL,
            ADD COLUMN verification_plan_checksum CHAR(71) NULL,
            ADD KEY unified_run_verification_task (scope_key, verification_task_id, created_at, run_id)
        """,
    )),
    *ASSET_MIGRATIONS,
    *WORKFLOW_MIGRATIONS,
    *PROFILE_MIGRATIONS,
    *PIN_MIGRATIONS,
    *EXECUTION_MIGRATIONS,
    *DEBUG_LINEAGE_MIGRATIONS,
    *DEBUG_EXECUTION_MIGRATIONS,
    *EXECUTION_INFRA_MIGRATIONS,
    *ORFS_RUN_MIGRATIONS,
    *ORFS_EXPERIMENT_MIGRATIONS,
    *REMOTE_PUBLICATION_MIGRATIONS,
    REGION_PROPOSAL_MIGRATION,
    *PHYSICAL_OPTIMIZATION_MIGRATIONS,
    IMPLEMENTATION_DEFAULTS_MIGRATION,
)
