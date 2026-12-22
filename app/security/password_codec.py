"""企业密码 scrypt 白名单；开发账号旧格式保持兼容。"""

import hashlib
import secrets
import threading

from app.errors import AuthenticationError

_CURRENT = (2**15, 8, 3)
_ALLOWED = {_CURRENT, (2**14, 8, 1)}
_GATE = threading.BoundedSemaphore(4)


def password_hash(password: str) -> str:
    if not 12 <= len(password) or len(password.encode()) > 1024:
        raise ValueError("密码需至少 12 个字符且最多 1024 UTF-8 字节")
    salt = secrets.token_bytes(16)
    with _GATE:
        digest = hashlib.scrypt(password.encode(), salt=salt, n=_CURRENT[0], r=_CURRENT[1], p=_CURRENT[2], dklen=32, maxmem=64*1024*1024)
    return "$".join(("scrypt", *map(str, _CURRENT), salt.hex(), digest.hex()))


def hash_material(encoded: str) -> tuple[tuple[int, int, int], bytes, bytes]:
    tag, n, r, p, salt, digest = encoded.split("$")
    parameters = (int(n), int(r), int(p))
    salt_bytes, expected = bytes.fromhex(salt), bytes.fromhex(digest)
    if tag != "scrypt" or parameters not in _ALLOWED or len(salt_bytes) != 16 or len(expected) != 32:
        raise ValueError("hash")
    return parameters, salt_bytes, expected


def password_matches(password: str, encoded: str) -> bool:
    try:
        parameters, salt_bytes, expected = hash_material(encoded)
        if len(password.encode()) > 1024:
            return False
        with _GATE:
            actual = hashlib.scrypt(password.encode(), salt=salt_bytes, n=parameters[0], r=parameters[1], p=parameters[2], dklen=32, maxmem=64*1024*1024)
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError) as exc:
        raise AuthenticationError("密码凭据不可用") from exc
