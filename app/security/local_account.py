"""本地开发者账户：只在 ``local_token`` 模式中提供交互式浏览器登录。

凭据由仓库外环境变量提供，源码与数据库都不保存明文密码。哈希使用标准库
``hashlib.scrypt``，格式固定为 ``scrypt$N$r$p$salt_hex$digest_hex``；参数在
校验时白名单化，避免环境变量被篡改后触发高成本或弱参数派生。
"""

from __future__ import annotations

import hashlib
import re
import secrets
from pathlib import Path

from app.errors import AuthenticationError, ConfigurationError
from app.security.auth_mode import LOCAL_SUBJECT_TOKEN

USERNAME_ENV = "CDA_LOCAL_DEV_USERNAME"
PASSWORD_HASH_ENV = "CDA_LOCAL_DEV_PASSWORD_HASH"
DEFAULT_LOCAL_DEV_ENV_FILE = Path.home() / ".config" / "chipdesign-agent" / "local-dev-login.env"

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SALT_BYTES = 16
_MAX_PASSWORD_BYTES = 1024
_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def hash_password(password: str) -> str:
    """为配置脚本生成带随机 salt 的 scrypt 哈希；返回值不含明文。"""

    if not isinstance(password, str) or not password or len(password.encode("utf-8")) > _MAX_PASSWORD_BYTES:
        raise ValueError("密码必须是非空 UTF-8 字符串，且不超过 1024 字节")
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
        maxmem=64 * 1024 * 1024,
    )
    return "$".join(
        (
            "scrypt",
            str(_SCRYPT_N),
            str(_SCRYPT_R),
            str(_SCRYPT_P),
            salt.hex(),
            digest.hex(),
        )
    )


class LocalDeveloperAccount:
    """单个本地开发者凭据；登录成功后复用现有本地管理员主体与授权。"""

    def __init__(self, username: str, password_hash: str) -> None:
        candidate = (username or "").strip()
        if not _USERNAME_PATTERN.fullmatch(candidate):
            raise ConfigurationError(
                "本地开发者用户名必须是 1..64 位字母、数字、点、下划线或连字符，且以字母或数字开头",
                env=USERNAME_ENV,
            )
        salt, expected = self._parse_hash(password_hash)
        self._username = candidate
        self._salt = salt
        self._expected = expected
        self._subject = LOCAL_SUBJECT_TOKEN

    @staticmethod
    def _parse_hash(encoded: str) -> tuple[bytes, bytes]:
        parts = (encoded or "").strip().split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            raise ConfigurationError(
                "本地开发者密码哈希格式非法；请使用 scripts/configure_local_dev_login.py 生成",
                env=PASSWORD_HASH_ENV,
            )
        try:
            parameters = (int(parts[1]), int(parts[2]), int(parts[3]))
            salt = bytes.fromhex(parts[4])
            expected = bytes.fromhex(parts[5])
        except ValueError as exc:
            raise ConfigurationError(
                "本地开发者密码哈希包含非法参数或十六进制值",
                env=PASSWORD_HASH_ENV,
            ) from exc
        if parameters != (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P):
            raise ConfigurationError(
                "本地开发者密码哈希参数不在白名单内",
                env=PASSWORD_HASH_ENV,
            )
        if len(salt) != _SALT_BYTES or len(expected) != _SCRYPT_DKLEN:
            raise ConfigurationError(
                "本地开发者密码哈希的 salt 或摘要长度非法",
                env=PASSWORD_HASH_ENV,
            )
        return salt, expected

    @property
    def username(self) -> str:
        return self._username

    @property
    def subject(self) -> str:
        return self._subject

    def authenticate(self, username: str, password: str) -> None:
        """用户名与密码统一返回 401；即使用户名错误也执行一次哈希校验。"""

        candidate = (username or "").strip()
        supplied = password if isinstance(password, str) else ""
        if len(supplied.encode("utf-8")) > _MAX_PASSWORD_BYTES:
            supplied = "x" * (_MAX_PASSWORD_BYTES + 1)
        actual = hashlib.scrypt(
            supplied.encode("utf-8"),
            salt=self._salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
            dklen=_SCRYPT_DKLEN,
            maxmem=64 * 1024 * 1024,
        )
        username_ok = secrets.compare_digest(candidate.encode("utf-8"), self._username.encode("utf-8"))
        password_ok = secrets.compare_digest(actual, self._expected)
        if not username_ok or not password_ok:
            raise AuthenticationError("用户名或密码错误")


__all__ = [
    "DEFAULT_LOCAL_DEV_ENV_FILE",
    "PASSWORD_HASH_ENV",
    "USERNAME_ENV",
    "LocalDeveloperAccount",
    "hash_password",
]
