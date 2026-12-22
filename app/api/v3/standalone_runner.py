"""Single-process Linux EDA bridge. No database, web session or API admin keys."""
from __future__ import annotations

import argparse
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

import uvicorn
from fastapi import FastAPI

from app.api.v3.http_cli_runner import register_http_cli_runner_routes
from app.errors import ConfigurationError
from app.runtime.workspace import scratch_root
from app.tools.eda.http_cli_runner import HTTPCLIRunner


def create_app() -> FastAPI:
    image = os.environ.get("EDA_DOCKER_IMAGE", "")
    if not re.fullmatch(r"(?:[a-z0-9][a-z0-9._/-]*@)?sha256:[0-9a-f]{64}", image) or image.endswith("0" * 64):
        raise ConfigurationError("Set EDA_DOCKER_IMAGE to an approved immutable Docker image digest")
    settings = {**os.environ, "EDA_ISOLATION": "docker", "EDA_REQUIRE_DOCKER": "1", "EDA_ALLOW_UNSAFE_NONE": "0"}
    jobs = scratch_root() / "standalone-eda" / "jobs"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        import fcntl

        jobs.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if jobs.parent.is_symlink():
            raise ConfigurationError("Invalid standalone runner state directory")
        with (jobs.parent / "runner.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            instance = HTTPCLIRunner(env=settings, jobs_root=jobs)
            app.state.runner = instance
            try:
                yield
            finally:
                instance.close(wait=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    until = os.environ.get("CDA_HTTP_CLI_RUNNER_PREVIOUS_UNTIL")
    register_http_cli_runner_routes(
        app, runner=lambda: app.state.runner, token=os.environ.get("CDA_HTTP_CLI_RUNNER_TOKEN", ""),
        previous_token=os.environ.get("CDA_HTTP_CLI_RUNNER_PREVIOUS_TOKEN", ""),
        previous_expires_at=datetime.fromisoformat(until) if until else None,
        allowed_cidrs=os.environ.get("CDA_HTTP_CLI_RUNNER_ALLOWED_CIDRS", "127.0.0.1/32,::1/128"),
    )
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Standalone ChipDesign HTTP CLI Runner")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8112)
    args = parser.parse_args()
    cert = os.environ.get("CDA_RUNNER_TLS_CERT")
    key = os.environ.get("CDA_RUNNER_TLS_KEY")
    if bool(cert) != bool(key) or (args.host not in {"127.0.0.1", "::1"} and
                                 (not cert or not os.environ.get("CDA_HTTP_CLI_RUNNER_ALLOWED_CIDRS"))):
        parser.error("External listeners require TLS certificate, key and explicit source CIDRs")
    uvicorn.run(create_app(), host=args.host, port=args.port, proxy_headers=False,
                ssl_certfile=cert, ssl_keyfile=key, workers=1, access_log=False)


if __name__ == "__main__":
    main()
