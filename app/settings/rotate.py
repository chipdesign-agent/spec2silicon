"""主密钥轮换命令（阶段 7）。

把 ``platform_settings`` 与 ``platform_llm_providers`` 里全部密文从旧主密钥重封到
新主密钥：

    CDA_SECRET_KEY=<旧钥> CDA_SECRET_KEY_NEW=<新钥> \\
        python -m app.settings.rotate --profile test

口径：

* 新旧主密钥都只来自环境变量（红线 7）；缺失、非法或新旧相同一律拒绝；
* 先对两张表做全量解密预检，再分别在**一个事务**里改完；任何一行解不开都在写入前中止；
* ``main`` profile 需要显式 ``--allow-production``，避免误在生产库上换钥；
* 只输出两张表的条数与 ``key_id``（主密钥短指纹，不是秘密），绝不打印密钥或明文；
* 轮换后要把新钥写回部署环境并重启服务，旧钥随即失效。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from app.errors import ChipDesignError, ConfigurationError
from app.observability.logging import configure_logging
from app.persistence.db_profiles import DatabaseProfile, resolve_profile
from app.persistence.platform_db import PlatformDatabase, PlatformSettings
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.settings.crypto import SECRET_KEY_ENV, SecretBox, parse_key
from app.settings.connections import personal_purpose
from app.settings.providers import organization_purpose, purpose_for

#: 新主密钥环境变量；轮换完成后由部署方替换 ``CDA_SECRET_KEY``。
NEW_SECRET_KEY_ENV = "CDA_SECRET_KEY_NEW"

REPO_ROOT = Path(__file__).resolve().parents[2]
_PROFILE_CHOICES = tuple(profile.value for profile in DatabaseProfile)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="设置中心主密钥轮换")
    parser.add_argument(
        "--profile",
        choices=_PROFILE_CHOICES,
        default=None,
        help="目标 profile；默认读取 CDA_MYSQL_PROFILE，未设置时为 main",
    )
    parser.add_argument(
        "--allow-production",
        action="store_true",
        help="允许对 main profile 执行轮换；test/scratch 不需要",
    )
    return parser


def resolve_boxes(env: Mapping[str, str]) -> tuple[SecretBox, SecretBox]:
    """解析旧钥与新钥；缺任一把或两把相同都拒绝。"""

    old_box = SecretBox.from_env(env)
    if old_box is None:
        raise ConfigurationError(
            f"轮换需要旧主密钥：先设置 {SECRET_KEY_ENV}", env=SECRET_KEY_ENV
        )
    raw_new = (env.get(NEW_SECRET_KEY_ENV) or "").strip()
    if not raw_new:
        raise ConfigurationError(
            f"轮换需要新主密钥：先设置 {NEW_SECRET_KEY_ENV}", env=NEW_SECRET_KEY_ENV
        )
    new_box = SecretBox(parse_key(raw_new))
    if new_box.key_id == old_box.key_id:
        raise ConfigurationError(
            "新旧主密钥相同：轮换没有意义，请生成新的 32 字节随机值",
            key_id=new_box.key_id,
        )
    return old_box, new_box


def rotate(
    profile: DatabaseProfile | str | None,
    *,
    allow_production: bool = False,
    env: Mapping[str, str] | None = None,
) -> tuple[DatabaseProfile, int, int, str, str]:
    """执行轮换；返回 ``(profile, 设置条数, 提供方条数, 旧 key_id, 新 key_id)``。"""

    source = os.environ if env is None else env
    selected = resolve_profile(profile, env=source)
    if selected is DatabaseProfile.MAIN and not allow_production:
        raise ConfigurationError(
            "main profile 的密钥轮换需要显式 --allow-production"
        )
    old_box, new_box = resolve_boxes(source)
    settings = PlatformSettings.from_env(source, profile=selected)
    if settings is None or settings.profile is not selected:
        raise ConfigurationError(
            "未配置平台数据库：请设置 CDA_MYSQL_<PROFILE>_HOST/USER/PASSWORD/DATABASE",
            profile=selected.value,
        )
    database = PlatformDatabase(settings)
    from app.persistence.identity_directory import IdentityTransaction, encode
    from app.security.identity_config_service import IdentityConfigService
    from app.settings.store import purpose_for as setting_purpose
    from app.persistence.model_connection_schema import MODEL_LAYOUTS, MODEL_MIGRATIONS
    from app.persistence.schema import verify_migrations

    def reseal(token: str, purpose: str) -> str:
        return new_box.encrypt(old_box.decrypt(token, purpose=purpose), purpose=purpose)

    # 所有密文在同一事务中读取、预检与重封；任一失败不提交部分新钥。
    with database.transaction() as conn:
        settings_rows = database.fetch_all(conn, "SELECT tenant_id,owner,setting_key,secret_token FROM platform_settings WHERE is_secret=1 FOR UPDATE")
        provider_rows = database.fetch_all(conn, "SELECT tenant_id,provider_id,api_key_token FROM platform_llm_providers WHERE api_key_token IS NOT NULL FOR UPDATE")
        model_tables = {layout.name for layout in MODEL_LAYOUTS}
        tables = database.fetch_all(conn, "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()")
        has_models = any(row["TABLE_NAME"] in model_tables for row in tables)
        personal_rows = []
        organization = {}
        if has_models:
            verify_migrations(conn, MODEL_MIGRATIONS, scope="企业模型连接轮换")
            personal_rows = database.fetch_all(conn, "SELECT tenant_id,owner_subject,connection_id,target_digest,secret_token "
                                               "FROM platform_model_connections WHERE secret_token IS NOT NULL FOR UPDATE")
            organization = {(row["tenant_id"], row["provider_id"]): row["target_digest"] for row in database.fetch_all(
                conn, "SELECT tenant_id,provider_id,target_digest FROM platform_model_organization FOR UPDATE")}
        version_rows = database.fetch_all(conn, "SELECT record_id,document_json,document_checksum FROM platform_oidc_config_versions FOR UPDATE")
        planned_settings = [(row, new_box.encrypt(old_box.decrypt(row["secret_token"], purpose=setting_purpose(row["tenant_id"], row["owner"], row["setting_key"])), purpose=setting_purpose(row["tenant_id"], row["owner"], row["setting_key"]))) for row in settings_rows]
        planned_providers = []
        for row in provider_rows:
            key = row["tenant_id"], row["provider_id"]
            purpose = organization_purpose(*key, organization[key]) if key in organization else purpose_for(*key)
            planned_providers.append((row, reseal(row["api_key_token"], purpose)))
        planned_personal = [(row, reseal(row["secret_token"], personal_purpose(
            row["tenant_id"], row["owner_subject"], row["connection_id"], row["target_digest"]))) for row in personal_rows]
        planned_versions = []
        for row in version_rows:
            document = IdentityTransaction._decode(row)
            if document.get("secret_token"):
                purpose = IdentityConfigService.purpose(document["version"])
                document["secret_token"] = new_box.encrypt(old_box.decrypt(document["secret_token"], purpose=purpose), purpose=purpose)
                planned_versions.append((row["record_id"], encode(document)))
        for row, token in planned_settings:
            database.execute(conn, "UPDATE platform_settings SET secret_token=%s WHERE tenant_id=%s AND owner=%s AND setting_key=%s", (token, row["tenant_id"], row["owner"], row["setting_key"]))
        for row, token in planned_providers:
            database.execute(conn, "UPDATE platform_llm_providers SET api_key_token=%s WHERE tenant_id=%s AND provider_id=%s", (token, row["tenant_id"], row["provider_id"]))
        for row, token in planned_personal:
            database.execute(conn, "UPDATE platform_model_connections SET secret_token=%s WHERE tenant_id=%s AND owner_subject=%s AND connection_id=%s",
                             (token, row["tenant_id"], row["owner_subject"], row["connection_id"]))
        for version, raw in planned_versions:
            database.execute(conn, "UPDATE platform_oidc_config_versions SET document_json=%s,document_checksum=%s WHERE record_id=%s", (raw, hashlib.sha256(raw.encode()).hexdigest(), version))
    return selected, len(planned_settings), len(planned_providers) + len(planned_personal), old_box.key_id, new_box.key_id


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    env_path = env_file_path(REPO_ROOT / ENV_FILE_NAME)
    loaded = load_env_file(env_path) if env_path is not None else []
    if loaded:
        print(f"已从 .env 读取：{', '.join(loaded)}（值不回显）", file=sys.stderr)

    args = _parser().parse_args(argv)
    selected, rotated, providers, old_key_id, new_key_id = rotate(
        args.profile, allow_production=args.allow_production
    )
    print(
        f"密钥轮换完成：profile={selected.value} settings={rotated} "
        f"model_credentials={providers} from={old_key_id} to={new_key_id}"
    )
    return 0


def cli(argv: list[str] | None = None) -> int:
    try:
        return main(argv)
    except ChipDesignError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(cli())


__all__ = ["NEW_SECRET_KEY_ENV", "cli", "main", "resolve_boxes", "rotate"]
