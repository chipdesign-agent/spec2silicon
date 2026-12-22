"""受控企业身份初始化/迁移/恢复 CLI；不打印凭据，不自动触及 main。"""

from __future__ import annotations

import argparse
import getpass
import json
import os
from pathlib import Path

from pydantic import SecretStr

from app.errors import AccessDeniedError, ConfigurationError, ConflictError
from app.persistence.identity_directory import IdentityRepository
from app.persistence.identity_store import MySQLDirectory, MySQLSessionStore
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.security.authorization import AuthorizationService
from app.security.identity_config_service import IdentityConfigService
from app.security.identity_models import IdentityUser, OidcDraft, pair_digest
from app.security.identity_service import IdentityService
from app.security.oidc import OidcSettings
from app.security.oidc_network import OidcNetwork
from app.security.password_codec import password_matches
from app.security.session import SessionService
from app.settings.crypto import SecretBox


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="企业身份的受控初始化、dry-run 与恢复")
    parser.add_argument("action", choices=["bootstrap", "dry-run", "import-environment", "bind-legacy", "enable-local", "disable-sso", "restore-user", "import-settings", "bootstrap-organization"])
    parser.add_argument("--profile", choices=["main", "test", "scratch"], default="scratch")
    parser.add_argument("--allow-production", action="store_true")
    parser.add_argument("--username")
    parser.add_argument("--subject")
    parser.add_argument("--tenant")
    parser.add_argument("--mapping", type=Path)
    args = parser.parse_args(argv)
    source = dict(os.environ)
    settings = PlatformSettings.from_env(source, profile=args.profile)
    if not settings:
        raise ConfigurationError("数据库 profile 未配置")
    if args.profile == "main" and args.action != "dry-run" and not args.allow_production:
        raise AccessDeniedError("main 写操作需要 --allow-production 及部署备份确认")
    database = PlatformDatabase(settings)
    repository = IdentityRepository(database)
    service = IdentityService(repository, AuthorizationService(MySQLDirectory(database)), SessionService(MySQLSessionStore(database)), env=source)
    if args.action == "dry-run":
        with repository.transaction() as tx:
            policy = tx.get("policy", "instance")
            users = tx.rows("users", limit=1000)
        with database.connection() as conn:
            subjects = database.fetch_all(conn, "SELECT DISTINCT subject FROM platform_memberships ORDER BY subject")
        print(json.dumps({"profile": args.profile, "initialized": policy is not None, "users_first_page": len(users),
                          "legacy_subjects": [row["subject"] for row in subjects],
                          "reserved_subjects": [row["subject"] for row in subjects if row["subject"] in {"user:local", "user:local-admin"}],
                          "notice": "No automatic subject claiming or owner migration"}, ensure_ascii=False))
        return 0
    if args.action == "bootstrap":
        if not args.username:
            parser.error("bootstrap 需要 --username")
        password = getpass.getpass("Initial Local password: ")
        if password != getpass.getpass("Confirm password: "):
            raise ConfigurationError("两次密码不一致")
        user = service.bootstrap(args.username, password)
        print(json.dumps(user.public(), ensure_ascii=False))
        return 0
    credential = source.get("CDA_RECOVERY_PASSWORD_HASH", "")
    if not credential or not password_matches(getpass.getpass("Deployment recovery password: "), credential):
        raise AccessDeniedError("恢复凭据校验失败")
    if args.action == "restore-user":
        if not args.subject:
            parser.error("restore-user 需要 --subject")
        password = getpass.getpass("New initial password: ")
        if password != getpass.getpass("Confirm password: "):
            raise ConfigurationError("两次密码不一致")
        service.recover_user(args.subject, password)
        print("Local administrator recovered; initial password must be changed on sign-in")
    elif args.action in {"enable-local", "disable-sso"}:
        with repository.transaction() as tx:
            policy = service.policy(tx, lock=True)
            if not service.local_admins(tx):
                raise ConflictError("必须先恢复可用 Local 管理员")
            policy.local_enabled = True
            policy.local_epoch += 1
            if args.action == "disable-sso":
                policy.active_version = None
                policy.oidc_epoch += 1
            policy.policy_revision += 1
            service.save_policy(tx, policy)
            service.audit(tx, args.action, "user:recovery")
        print("Recovery policy updated; no engineering data modified")
    elif args.action == "bootstrap-organization":
        if not args.subject or not args.tenant:
            parser.error("bootstrap-organization 需要 --subject 和 --tenant")
        from app.security.bootstrap import bootstrap_tenant
        service.user(args.subject)
        result = bootstrap_tenant(database, tenant=args.tenant, display_name=args.tenant,
                                  admin_subject=args.subject, env=source)
        print(json.dumps(result.describe(), ensure_ascii=False))
    elif args.action == "import-settings":
        if not args.tenant:
            parser.error("import-settings 必须显式指定 --tenant；不会自动选择或混合来源")
        from app.settings.store import SettingsStore
        box = SecretBox.from_env(source)
        reader = SettingsStore(database, box=box)
        values = {name: reader.read(args.tenant, "identity.oidc_" + name) or "" for name in
                  ("issuer", "client_id", "client_secret", "scopes", "groups_claim", "token_auth_method")}
        draft = OidcDraft(issuer=values["issuer"], client_id=values["client_id"], scopes=values["scopes"] or "openid profile email",
                         groups_claim=values["groups_claim"] or "groups", secret_action="replace" if values["client_secret"] else "clear",
                         client_secret=SecretStr(values["client_secret"]) if values["client_secret"] else None,
                         token_auth_method=values["token_auth_method"] or ("client_secret_basic" if values["client_secret"] else "none"))
        manager = IdentityConfigService(service, box, OidcNetwork(source), public_base_url=source.get("CDA_PUBLIC_BASE_URL", ""))
        version = manager.save("user:recovery", draft, service.policy().policy_revision, source="legacy_database")
        print(json.dumps({"draft_version": version.version, "activated": False}, ensure_ascii=False))
    elif args.action == "import-environment":
        try:
            cfg = OidcSettings.from_env(source)
        except ValueError:
            raise ConfigurationError("环境 OIDC 参数不完整或不合法") from None
        from app.security.oidc import GroupRoleMapping
        role_file = source.get("CDA_OIDC_ROLE_MAP_FILE", "")
        mapping = GroupRoleMapping.from_file(role_file) if role_file else GroupRoleMapping.empty()
        manager = IdentityConfigService(service, SecretBox.from_env(source), OidcNetwork(source), public_base_url=source.get("CDA_PUBLIC_BASE_URL", ""))
        draft = OidcDraft(issuer=cfg.issuer, client_id=cfg.client_id, scopes=" ".join(cfg.scopes), groups_claim=cfg.groups_claim,
                         token_auth_method=cfg.auth_method, secret_action="replace" if cfg.client_secret else "clear",
                         client_secret=SecretStr(cfg.client_secret) if cfg.client_secret else None, grants=list(mapping._grants))
        if cfg.redirect_uri != manager.base_url + "/api/v3/auth/callback":
            raise ConfigurationError("环境 Redirect URI 与公共部署地址不一致，拒绝接管")
        version = manager.save("user:recovery", draft, service.policy().policy_revision, source="legacy_environment")
        with repository.transaction() as tx:
            policy = service.policy(tx, lock=True)
            if policy.active_version or policy.activated_versions:
                raise ConflictError("环境接管只允许首次执行；不能覆盖已受管 Provider")
            if not service.local_admins(tx):
                raise ConflictError("接管前需要可用 Local 管理员")
            policy.active_version = version.version
            policy.needs_retest = True
            policy.activated_versions.append(version.version)
            policy.oidc_epoch += 1
            policy.policy_revision += 1
            service.save_policy(tx, policy)
            service.audit(tx, "legacy_environment_import", "user:recovery", target=version.version, reason="needs_retest")
        print("Imported legacy active configuration; new login tests have NOT been performed")
    elif args.action == "bind-legacy":
        if not args.mapping:
            parser.error("bind-legacy 需要 --mapping 的人工确认 JSON")
        mappings = json.loads(args.mapping.read_text(encoding="utf-8"))
        with repository.transaction() as tx:
            service.policy(tx, lock=True)
            for mapping in mappings:
                issuer, sub, subject = mapping["issuer"], mapping["sub"], mapping["subject"]
                if subject in {"user:local", "user:local-admin", "user:recovery"} or not mapping.get("evidence"):
                    raise AccessDeniedError("保留主体或无证据的旧关联被拒绝")
                digest = pair_digest(issuer, sub)
                if tx.get("external", digest) or tx.get("users", subject):
                    raise ConflictError("旧身份已被关联，需要人工核查")
                if not subject.startswith("user:") or len(subject) > 120:
                    raise ConfigurationError("旧 subject 格式非法")
                tx.put("users", subject, IdentityUser(subject=subject, display_name="Migrated OIDC user").stored(), new=True)
                tx.put("external", digest, {"issuer": issuer, "sub": sub, "subject": subject, "evidence": mapping["evidence"]}, new=True)
                service.audit(tx, "legacy_identity_bound", "user:recovery", target=subject)
        print("Verified mappings imported; historical owner, scope and artifacts remain unchanged")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
