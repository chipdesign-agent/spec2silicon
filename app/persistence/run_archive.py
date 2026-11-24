"""旧 SQLite 运行库的只读归档（只导出，不导入）。

归档目录包含：

* ``runs.jsonl``：每个 SQLite 行一条规范化 JSON；
* ``manifest.json``：源库 checksum、JSONL checksum、总行数、每表行数、每行 sha256。

源库始终以 ``mode=ro&immutable=1`` 打开。导出后会重新只读打开源库，逐行核对
JSONL、行数、checksum 与表清单；全部通过后才把暂存目录原子改名为目标目录。
原 SQLite 不删除、不改写，也不提供导入或重新打开旧库的运行路径。
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import sqlite3
import uuid
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.errors import ConfigurationError, StorageBackendError

ARCHIVE_FORMAT_VERSION = 1
JSONL_NAME = "runs.jsonl"
MANIFEST_NAME = "manifest.json"
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class ArchiveResult:
    archive_dir: Path
    manifest_path: Path
    jsonl_path: Path
    row_count: int
    database_sha256: str


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"__sqlite_blob_base64__": base64.b64encode(value).decode("ascii")}
    if isinstance(value, float) and not math.isfinite(value):
        return {"__sqlite_float__": str(value)}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _row_object(columns: tuple[str, ...], values: tuple[Any, ...]) -> dict[str, Any]:
    return {column: _json_value(value) for column, value in zip(columns, values, strict=True)}


def _canonical_json(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _manifest_int(value: Any, *, field: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigurationError("归档 manifest 整数字段无效", field=field)
    return value


def _manifest_sha256(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or _SHA256_PATTERN.fullmatch(value) is None:
        raise ConfigurationError("归档 manifest sha256 字段无效", field=field)
    return value


def _manifest_text(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ConfigurationError("归档 manifest 文本字段无效", field=field)
    return value


def _jsonl_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError as exc:
        raise StorageBackendError("无法读取 SQLite 归档 JSONL 大小", error=str(exc)) from exc


def _connect_read_only(source: Path) -> sqlite3.Connection:
    # immutable=1 禁止 SQLite 创建锁、journal 或 WAL sidecar；调用方须确保 WAL 已合并。
    uri = source.resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn


def _source_path(source: Path) -> Path:
    resolved = source.expanduser().resolve()
    if not resolved.is_file():
        raise ConfigurationError("旧 SQLite 源文件不存在", source=str(resolved))
    wal = Path(str(resolved) + "-wal")
    try:
        has_wal = wal.is_file() and wal.stat().st_size > 0
    except OSError as exc:
        raise ConfigurationError("无法检查旧 SQLite WAL 状态", source=str(resolved)) from exc
    if has_wal:
        raise ConfigurationError(
            "旧 SQLite 存在未合并 WAL；请先由原服务正常关闭并合并 WAL，再执行只读归档",
            source=str(resolved),
            wal=str(wal),
        )
    return resolved


def _schema(conn: sqlite3.Connection) -> tuple[int, tuple[str, ...]]:
    check = conn.execute("PRAGMA quick_check").fetchone()
    if check is None or str(check[0]).lower() != "ok":
        raise ConfigurationError("旧 SQLite quick_check 未通过", detail=None if check is None else check[0])
    user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    rows = conn.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return user_version, tuple(str(row[0]) for row in rows)


def _rows(conn: sqlite3.Connection, table: str) -> Iterator[tuple[tuple[str, ...], tuple[Any, ...]]]:
    quoted_table = _quote_identifier(table)
    cursor = conn.execute(f"SELECT * FROM {quoted_table}")
    columns = tuple(str(item[0]) for item in cursor.description or ())
    if not columns:
        return
    order = ", ".join(_quote_identifier(column) for column in columns)
    cursor.close()
    cursor = conn.execute(f"SELECT * FROM {quoted_table} ORDER BY {order}")
    try:
        for values in cursor:
            yield columns, tuple(values)
    finally:
        cursor.close()


def _line(table: str, row_index: int, row: Mapping[str, Any]) -> bytes:
    return _canonical_json({"table": table, "row_index": row_index, "row": row}) + b"\n"


def _load_manifest(archive_dir: Path) -> dict[str, Any]:
    path = archive_dir / MANIFEST_NAME
    if not path.is_file():
        raise ConfigurationError("归档缺少 manifest.json", archive=str(archive_dir))
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigurationError("归档 manifest 无法解析", archive=str(archive_dir)) from exc
    if not isinstance(payload, dict):
        raise ConfigurationError("归档 manifest 必须是 JSON 对象")
    version = _manifest_int(
        payload.get("format_version"), field="format_version", minimum=1
    )
    if version != ARCHIVE_FORMAT_VERSION:
        raise ConfigurationError("不支持的归档格式版本", version=version)
    if payload.get("status") != "verified":
        raise ConfigurationError("归档未标记为 verified")
    return payload


def _verify_payload(
    archive_dir: Path,
    manifest: Mapping[str, Any],
    *,
    source: Path,
) -> tuple[int, str]:
    jsonl_path = archive_dir / JSONL_NAME
    jsonl_meta = manifest.get("jsonl")
    if not isinstance(jsonl_meta, dict) or not jsonl_path.is_file():
        raise ConfigurationError("归档缺少 runs.jsonl 或 jsonl 元数据")
    if _manifest_text(jsonl_meta.get("path"), field="jsonl.path") != JSONL_NAME:
        raise ConfigurationError("归档 JSONL 路径与 manifest 不一致")
    jsonl_size = _manifest_int(jsonl_meta.get("size_bytes"), field="jsonl.size_bytes")
    jsonl_sha256 = _manifest_sha256(jsonl_meta.get("sha256"), field="jsonl.sha256")
    expected_lines = _manifest_int(
        jsonl_meta.get("line_count"), field="jsonl.line_count"
    )
    try:
        if jsonl_path.stat().st_size != jsonl_size:
            raise ConfigurationError("归档 JSONL 大小与 manifest 不一致")
        if _sha256_file(jsonl_path) != jsonl_sha256:
            raise ConfigurationError("归档 JSONL checksum 与 manifest 不一致")
    except OSError as exc:
        raise ConfigurationError("无法读取归档 JSONL 进行校验") from exc

    database_sha256 = _manifest_sha256(
        manifest.get("database_sha256"), field="database_sha256"
    )
    database_size = _manifest_int(
        manifest.get("database_size_bytes"), field="database_size_bytes"
    )
    source_meta = manifest.get("source")
    if not isinstance(source_meta, dict):
        raise ConfigurationError("归档 manifest 缺少源库元数据")
    _manifest_text(source_meta.get("path"), field="source.path")
    source_size = _manifest_int(source_meta.get("size_bytes"), field="source.size_bytes")
    source_sha256 = _manifest_sha256(source_meta.get("sha256"), field="source.sha256")
    if source_meta.get("open_mode") != "ro+immutable":
        raise ConfigurationError("归档 manifest 的源库打开模式不是 ro+immutable")
    if source_sha256 != database_sha256 or source_size != database_size:
        raise ConfigurationError("归档 manifest 的源库 checksum 或大小记录互相不一致")
    try:
        if source.stat().st_size != database_size:
            raise ConfigurationError("源 SQLite 大小与归档记录不一致")
        if _sha256_file(source) != database_sha256:
            raise ConfigurationError("源 SQLite checksum 与归档记录不一致")
    except OSError as exc:
        raise ConfigurationError("无法读取源 SQLite 进行归档校验") from exc

    line_meta = manifest.get("lines")
    table_meta = manifest.get("tables")
    if not isinstance(line_meta, list) or not isinstance(table_meta, list):
        raise ConfigurationError("归档 manifest 缺少逐行或逐表校验信息")
    row_count = _manifest_int(manifest.get("row_count"), field="row_count")
    if row_count != expected_lines or len(line_meta) != expected_lines:
        raise ConfigurationError("归档总行数与 JSONL 行数不一致")
    user_version = _manifest_int(manifest.get("user_version"), field="user_version")
    logical_sha256 = _manifest_sha256(
        manifest.get("logical_sha256"), field="logical_sha256"
    )

    expected_tables: dict[str, int] = {}
    table_records: dict[str, Mapping[str, Any]] = {}
    for index, item in enumerate(table_meta):
        if not isinstance(item, dict):
            raise ConfigurationError("归档 manifest 表校验项必须是对象", index=index)
        name = _manifest_text(item.get("name"), field=f"tables[{index}].name")
        if name in expected_tables:
            raise ConfigurationError("归档 manifest 包含重复表名", table=name)
        expected_tables[name] = _manifest_int(
            item.get("row_count"), field=f"tables[{index}].row_count"
        )
        _manifest_sha256(item.get("sha256"), field=f"tables[{index}].sha256")
        table_records[name] = item
    if sum(expected_tables.values()) != row_count:
        raise ConfigurationError("归档 manifest 各表行数之和与总行数不一致")

    next_row: dict[str, int] = {name: 1 for name in expected_tables}
    for index, item in enumerate(line_meta):
        if not isinstance(item, dict):
            raise ConfigurationError("归档 manifest 逐行校验项必须是对象", index=index)
        line = _manifest_int(item.get("line"), field=f"lines[{index}].line", minimum=1)
        table = _manifest_text(item.get("table"), field=f"lines[{index}].table")
        row_index = _manifest_int(
            item.get("row_index"), field=f"lines[{index}].row_index", minimum=1
        )
        _manifest_sha256(item.get("sha256"), field=f"lines[{index}].sha256")
        if line != index + 1:
            raise ConfigurationError("归档 manifest 逐行行号不连续", line=line)
        if table not in next_row or row_index != next_row[table]:
            raise ConfigurationError("归档 manifest 逐行表名或行序号不连续", line=line)
        next_row[table] += 1

    logical = hashlib.sha256()
    try:
        conn = _connect_read_only(source)
    except sqlite3.Error as exc:
        raise ConfigurationError("无法只读打开源 SQLite 进行归档校验") from exc
    try:
        actual_user_version, tables = _schema(conn)
        if actual_user_version != user_version:
            raise ConfigurationError("源 SQLite user_version 与归档记录不一致")
        if set(tables) != set(expected_tables):
            raise ConfigurationError("源 SQLite 表清单与归档记录不一致")

        line_index = 0
        with jsonl_path.open("rb") as stream:
            for table in tables:
                table_digest = hashlib.sha256()
                count = 0
                for columns, values in _rows(conn, table):
                    count += 1
                    row = _row_object(columns, values)
                    raw = _line(table, count, row)
                    table_digest.update(raw)
                    logical.update(raw)
                    exported = stream.readline()
                    if not exported:
                        raise ConfigurationError("归档 JSONL 行数少于源库")
                    try:
                        decoded = json.loads(exported)
                    except (UnicodeError, json.JSONDecodeError) as exc:
                        raise ConfigurationError("归档 JSONL 存在无法解析的行") from exc
                    expected = {"table": table, "row_index": count, "row": row}
                    if decoded != expected:
                        raise ConfigurationError(
                            "归档 JSONL 与源 SQLite 逐行内容不一致",
                            table=table,
                            row_index=count,
                        )
                    if line_index >= len(line_meta):
                        raise ConfigurationError("归档 manifest 缺少逐行 checksum")
                    recorded = line_meta[line_index]
                    if (
                        recorded.get("line") != line_index + 1
                        or recorded.get("table") != table
                        or recorded.get("row_index") != count
                        or recorded.get("sha256") != _sha256_bytes(exported)
                    ):
                        raise ConfigurationError(
                            "归档 manifest 逐行 checksum 不匹配", line=line_index + 1
                        )
                    line_index += 1
                if count != expected_tables[table]:
                    raise ConfigurationError(
                        "源 SQLite 表行数与归档记录不一致", table=table
                    )
                recorded_table = table_records[table]
                if (
                    recorded_table.get("row_count") != count
                    or recorded_table.get("sha256") != table_digest.hexdigest()
                ):
                    raise ConfigurationError("归档表 checksum 不匹配", table=table)
            if stream.read(1):
                raise ConfigurationError("归档 JSONL 行数多于源库")
        if line_index != expected_lines:
            raise ConfigurationError("归档 JSONL 实际行数与 manifest 不一致")
    except sqlite3.Error as exc:
        raise ConfigurationError("只读核对源 SQLite 失败", error=str(exc)) from exc
    except OSError as exc:
        raise ConfigurationError("无法读取归档 JSONL 或源 SQLite 进行复核") from exc
    finally:
        conn.close()

    if logical.hexdigest() != logical_sha256:
        raise ConfigurationError("归档逻辑内容 checksum 不匹配")
    try:
        if (
            source.stat().st_size != database_size
            or _sha256_file(source) != database_sha256
        ):
            raise ConfigurationError("归档校验期间源 SQLite 发生变化")
    except OSError as exc:
        raise ConfigurationError("归档校验结束时无法复核源 SQLite") from exc
    return row_count, database_sha256


def verify_archive(archive_dir: Path, *, source: Path | None = None) -> ArchiveResult:
    """校验归档目录；默认使用 manifest 记录的源 SQLite 路径。"""

    resolved_archive = archive_dir.expanduser().resolve()
    manifest = _load_manifest(resolved_archive)
    source_meta = manifest.get("source")
    if source is None:
        if not isinstance(source_meta, dict):
            raise ConfigurationError("归档 manifest 缺少源 SQLite 路径")
        source = Path(
            _manifest_text(source_meta.get("path"), field="source.path")
        )
    resolved_source = _source_path(source)
    row_count, database_sha256 = _verify_payload(
        resolved_archive, manifest, source=resolved_source
    )
    return ArchiveResult(
        archive_dir=resolved_archive,
        manifest_path=resolved_archive / MANIFEST_NAME,
        jsonl_path=resolved_archive / JSONL_NAME,
        row_count=row_count,
        database_sha256=database_sha256,
    )


def archive_sqlite(source: Path, output: Path) -> ArchiveResult:
    """只读导出 SQLite；目标目录必须不存在，任何已有文件都不会被覆盖。"""

    resolved_source = _source_path(source)
    resolved_output = output.expanduser().resolve()
    if resolved_output.exists():
        raise ConfigurationError("归档目标已存在，拒绝覆盖", output=str(resolved_output))
    staging = resolved_output.parent / f".{resolved_output.name}.staging-{uuid.uuid4().hex}"
    try:
        resolved_output.parent.mkdir(parents=True, exist_ok=True)
        staging.mkdir(mode=0o700, exist_ok=False)
    except OSError as exc:
        raise StorageBackendError("创建 SQLite 归档暂存目录失败", error=str(exc)) from exc

    try:
        database_sha256 = _sha256_file(resolved_source)
        database_size = resolved_source.stat().st_size
    except OSError as exc:
        raise ConfigurationError("无法读取源 SQLite 生成归档校验信息") from exc
    created_at = _utc_now()
    line_meta: list[dict[str, Any]] = []
    table_meta: list[dict[str, Any]] = []
    logical = hashlib.sha256()
    jsonl_digest = hashlib.sha256()
    row_count = 0
    try:
        conn = _connect_read_only(resolved_source)
    except sqlite3.Error as exc:
        raise ConfigurationError("无法只读打开旧 SQLite", source=str(resolved_source)) from exc
    try:
        user_version, tables = _schema(conn)
        with (staging / JSONL_NAME).open("xb") as stream:
            for table in tables:
                table_digest = hashlib.sha256()
                count = 0
                for columns, values in _rows(conn, table):
                    count += 1
                    row_count += 1
                    raw = _line(table, count, _row_object(columns, values))
                    stream.write(raw)
                    line_hash = _sha256_bytes(raw)
                    jsonl_digest.update(raw)
                    table_digest.update(raw)
                    logical.update(raw)
                    line_meta.append(
                        {
                            "line": row_count,
                            "table": table,
                            "row_index": count,
                            "sha256": line_hash,
                        }
                    )
                table_meta.append(
                    {
                        "name": table,
                        "row_count": count,
                        "sha256": table_digest.hexdigest(),
                    }
                )
            stream.flush()
    except sqlite3.Error as exc:
        raise ConfigurationError("只读导出旧 SQLite 失败", error=str(exc)) from exc
    except OSError as exc:
        raise StorageBackendError("写入 SQLite 归档 JSONL 失败", error=str(exc)) from exc
    finally:
        conn.close()

    jsonl_path = staging / JSONL_NAME
    try:
        if _sha256_file(resolved_source) != database_sha256:
            raise ConfigurationError("导出期间源 SQLite 发生变化，归档未完成")
    except OSError as exc:
        raise ConfigurationError("导出结束时无法复核源 SQLite") from exc
    manifest: dict[str, Any] = {
        "format_version": ARCHIVE_FORMAT_VERSION,
        "status": "verified",
        "created_at": created_at,
        "verified_at": _utc_now(),
        "source": {
            "path": str(resolved_source),
            "size_bytes": database_size,
            "sha256": database_sha256,
            "open_mode": "ro+immutable",
        },
        "database_sha256": database_sha256,
        "database_size_bytes": database_size,
        "user_version": user_version,
        "logical_sha256": logical.hexdigest(),
        "row_count": row_count,
        "tables": table_meta,
        "lines": line_meta,
        "jsonl": {
            "path": JSONL_NAME,
            "size_bytes": _jsonl_size(jsonl_path),
            "sha256": jsonl_digest.hexdigest(),
            "line_count": row_count,
        },
    }
    try:
        (staging / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise StorageBackendError("写入 SQLite 归档 manifest 失败", error=str(exc)) from exc

    # 在暂存目录完成完整复核；失败时保留现场，不删除任何文件。
    verify_archive(staging, source=resolved_source)
    try:
        staging.rename(resolved_output)
    except OSError as exc:
        raise StorageBackendError(
            "提交 SQLite 归档目录失败；暂存目录已保留", error=str(exc)
        ) from exc
    return ArchiveResult(
        archive_dir=resolved_output,
        manifest_path=resolved_output / MANIFEST_NAME,
        jsonl_path=resolved_output / JSONL_NAME,
        row_count=row_count,
        database_sha256=database_sha256,
    )


__all__ = [
    "ARCHIVE_FORMAT_VERSION",
    "ArchiveResult",
    "archive_sqlite",
    "verify_archive",
]
