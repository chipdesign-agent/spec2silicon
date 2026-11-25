"""设置中心密文：AES-256-GCM，主密钥只来自环境变量 ``CDA_SECRET_KEY``。

口径（缺一条都会让密文变成“看起来加密”的摆设）：

* 密钥必须是 32 字节：base64 或 64 位十六进制，其它长度一律 ``ConfigurationError``；
* 密文形状 ``v1.<key_id>.<base64(nonce|tag|ciphertext)>``，``key_id`` 是主密钥的
  短指纹，用于轮换时判断记录由哪把钥匙封存；它本身不是秘密；
* 加密时绑定用途（AAD，通常写设置名）：把密文抄到别的设置名下解不开，而不是
  “能解开就说明对”；
* 缺主密钥而库里已有密文时 fail-closed，不跳过、不返回空串、不把明文当密文；
* 对外只展示末四位，长度不足以遮住时一律不展示原值。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import secrets
from collections.abc import Iterable, Mapping

from Crypto.Cipher import AES

from app.errors import ConfigurationError

#: 主密钥环境变量名；与 ``CDA_SECRET_*``（协议网关按名解引用）不是一回事。
SECRET_KEY_ENV = "CDA_SECRET_KEY"

KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
TOKEN_VERSION = "v1"
#: 对外展示的最大原值长度：比这更短的值整体遮住，避免“末四位”本身就是全部内容。
MIN_MASKABLE_LEN = 8


def key_id_for(key: bytes) -> str:
    """主密钥的短指纹（8 个十六进制字符）；只用于识别轮换前后的密文。"""

    return hashlib.sha256(key).hexdigest()[:8]


def parse_key(raw: str | None) -> bytes:
    """解析主密钥；空值返回的调用方要先判断“是否允许没有密钥”。"""

    text = (raw or "").strip()
    if not text:
        raise ConfigurationError(
            f"{SECRET_KEY_ENV} 未设置：设置中心的密文字段必须有一把主密钥",
            env=SECRET_KEY_ENV,
            hint="生成 32 字节随机值并以 base64 写入环境变量，例如 "
            "python -c \"import base64,secrets;print(base64.b64encode(secrets.token_bytes(32)).decode())\"",
        )
    candidate: bytes | None = None
    if len(text) == KEY_BYTES * 2:
        try:
            candidate = bytes.fromhex(text)
        except ValueError:
            candidate = None
    if candidate is None:
        try:
            candidate = base64.b64decode(text, validate=True)
        except (binascii.Error, ValueError):
            candidate = None
    if candidate is None or len(candidate) != KEY_BYTES:
        raise ConfigurationError(
            f"{SECRET_KEY_ENV} 必须是 32 字节的 base64 或 64 位十六进制",
            env=SECRET_KEY_ENV,
            length=len(text),
        )
    return candidate


def mask_secret(value: str) -> str:
    """只保留末四位；短于阈值时整体遮住，绝不把原值当“末四位”展示。"""

    if not value:
        return ""
    if len(value) < MIN_MASKABLE_LEN:
        return "••••"
    return f"••••{value[-4:]}"


class SecretBox:
    """一把主密钥对应的加解密器；不持有明文，也不缓存解密结果。"""

    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_BYTES:
            raise ConfigurationError("主密钥长度必须是 32 字节", length=len(key))
        self._key = key
        self._key_id = key_id_for(key)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> SecretBox | None:
        """未配置主密钥时返回 ``None``；配置了但非法则直接报错。"""

        raw = (env.get(SECRET_KEY_ENV) or "").strip()
        if not raw:
            return None
        return cls(parse_key(raw))

    @property
    def key_id(self) -> str:
        return self._key_id

    def encrypt(self, plaintext: str, *, purpose: str) -> str:
        """加密并绑定用途；同一明文每次得到不同密文（随机 nonce）。"""

        _require_purpose(purpose)
        nonce = secrets.token_bytes(NONCE_BYTES)
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce, mac_len=TAG_BYTES)
        cipher.update(purpose.encode())
        body, tag = cipher.encrypt_and_digest(plaintext.encode())
        payload = base64.b64encode(nonce + tag + body).decode("ascii")
        return f"{TOKEN_VERSION}.{self._key_id}.{payload}"

    def decrypt(self, token: str, *, purpose: str) -> str:
        """解密；版本、指纹、标签、用途任一不符都视为无法解密。"""

        _require_purpose(purpose)
        version, key_id, payload = _split_token(token)
        if version != TOKEN_VERSION:
            raise ConfigurationError(
                "密文版本不受支持", version=version, expected=TOKEN_VERSION
            )
        if key_id != self._key_id:
            raise ConfigurationError(
                "密文由另一把主密钥封存：先完成密钥轮换或恢复对应密钥",
                key_id=key_id,
                current=self._key_id,
                purpose=purpose,
            )
        try:
            raw = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ConfigurationError("密文载荷不是合法 base64", purpose=purpose) from exc
        if len(raw) <= NONCE_BYTES + TAG_BYTES:
            raise ConfigurationError("密文载荷长度不足", purpose=purpose)
        nonce = raw[:NONCE_BYTES]
        tag = raw[NONCE_BYTES : NONCE_BYTES + TAG_BYTES]
        body = raw[NONCE_BYTES + TAG_BYTES :]
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=nonce, mac_len=TAG_BYTES)
        cipher.update(purpose.encode())
        try:
            plain = cipher.decrypt_and_verify(body, tag)
        except ValueError as exc:
            raise ConfigurationError(
                "密文校验失败：主密钥或用途不匹配，或密文被改动", purpose=purpose
            ) from exc
        try:
            return plain.decode()
        except UnicodeDecodeError as exc:
            raise ConfigurationError("密文解密后不是合法文本", purpose=purpose) from exc


def _require_purpose(purpose: str) -> None:
    if not purpose or not purpose.strip():
        raise ConfigurationError("密文必须绑定用途（设置名），否则无法防止张冠李戴")


def _split_token(token: str) -> tuple[str, str, str]:
    parts = (token or "").split(".")
    if len(parts) != 3 or not all(parts):
        raise ConfigurationError("密文格式应为 v1.<key_id>.<载荷>")
    return parts[0], parts[1], parts[2]


def require_box_for_existing(
    box: SecretBox | None, ciphertexts: Iterable[str | None]
) -> SecretBox | None:
    """库里已有密文而进程没有主密钥时启动失败，而不是把字段读成空。"""

    present = [item for item in ciphertexts if item]
    if present and box is None:
        raise ConfigurationError(
            f"库中已有密文设置，但进程没有 {SECRET_KEY_ENV}：拒绝以无密钥状态启动",
            env=SECRET_KEY_ENV,
            encrypted_fields=len(present),
            hint="恢复原主密钥，或先执行密钥轮换并写入新密钥后再启动",
        )
    return box


__all__ = [
    "KEY_BYTES",
    "MIN_MASKABLE_LEN",
    "SECRET_KEY_ENV",
    "SecretBox",
    "TOKEN_VERSION",
    "key_id_for",
    "mask_secret",
    "parse_key",
    "require_box_for_existing",
]
