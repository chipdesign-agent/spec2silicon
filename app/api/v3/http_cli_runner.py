"""Internal authenticated HTTP endpoint for the deterministic CLI bridge."""

from __future__ import annotations

import hmac
import json
import ipaddress
import logging
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.tools.eda.http_cli_runner import HTTPCLIRunner
from app.tools.eda.remote_adapter import REMOTE_OPERATIONS

MAX_BODY_BYTES = 9 * 1024 * 1024


def register_http_cli_runner_routes(
    app: FastAPI, *, runner: HTTPCLIRunner | Callable[[], HTTPCLIRunner], token: str, previous_token: str = "",
    previous_expires_at: datetime | None = None, allowed_cidrs: str = "127.0.0.1/32,::1/128",
) -> None:
    if len(token) < 32 or (previous_token and (len(previous_token) < 32 or previous_expires_at is None or previous_expires_at.tzinfo is None)):
        raise ValueError("HTTP CLI runner requires strong keys and an explicit previous-key expiry")
    networks = tuple(ipaddress.ip_network(item.strip()) for item in allowed_cidrs.split(",") if item.strip())
    if not networks:
        raise ValueError("HTTP CLI runner requires an explicit network allowlist")

    @app.post("/api/v3/internal/eda/http-cli-bridge", include_in_schema=False)
    async def http_cli_bridge(request: Request) -> JSONResponse:
        authorization = request.headers.get("authorization", "")
        supplied = authorization[7:] if authorization.startswith("Bearer ") else ""
        current_key = bool(supplied and hmac.compare_digest(supplied, token))
        previous_key = bool(supplied and previous_token and hmac.compare_digest(supplied, previous_token)
                            and previous_expires_at and datetime.now(UTC) < previous_expires_at)
        if not (current_key or previous_key):
            return JSONResponse({"detail": "unauthorized"}, status_code=401)
        try:
            address = ipaddress.ip_address(request.client.host if request.client else "")
        except ValueError:
            return JSONResponse({"detail": "source unavailable"}, status_code=403)
        if request.headers.get("x-forwarded-for") or not any(address in net for net in networks):
            return JSONResponse({"detail": "source denied"}, status_code=403)

        operation = request.headers.get("x-cda-operation", "")
        if operation not in REMOTE_OPERATIONS:
            return JSONResponse({"detail": "unsupported operation"}, status_code=400)
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
            return JSONResponse({"detail": "request exceeds bridge limit"}, status_code=413)
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return JSONResponse({"detail": "request exceeds bridge limit"}, status_code=413)
            chunks.append(chunk)
        raw = b"".join(chunks)
        try:
            payload: object = {} if not raw else json.loads(raw.decode("utf-8"))
            instance = runner() if callable(runner) else runner
            response = await run_in_threadpool(instance.dispatch, operation, payload)
        except (UnicodeDecodeError, ValueError, ValidationError, TypeError):
            return JSONResponse({"detail": "invalid bridge request"}, status_code=422)
        except Exception:
            # Detailed execution diagnostics stay in the protected job ledger.
            return JSONResponse({"detail": "runner operation failed"}, status_code=500)
        logging.getLogger("api.v3.http_cli_runner").info("infrastructure CLI operation completed", extra={"operation": operation, "key_id": "current" if current_key else "previous"})
        return JSONResponse(response, headers={"Cache-Control": "no-store"})


__all__ = ["register_http_cli_runner_routes"]
