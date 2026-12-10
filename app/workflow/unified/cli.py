"""产品自动化提交：仅通过工作区 v3 API 运行显式指定的不可变 Revision。"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Sequence

import httpx
from pydantic import ValidationError

from app.api.v3.unified_runs import RunCreateRequest, RunCreateView
from app.security.scope import SCOPE_ID_PATTERN

TOKEN_ENV = "CDA_SERVICE_TOKEN"
ID = re.compile(r"[0-9a-f]{32}")
KEY = re.compile(r"[A-Za-z0-9._:-]{1,128}")
CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


class SubmissionError(Exception):
    """仅携带可安全输出的提交失败信息。"""

    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _failure(response: httpx.Response) -> SubmissionError:
    try:
        body = response.json()
    except ValueError:
        body = None
    code = body.get("code") if isinstance(body, dict) else None
    return SubmissionError(
        code if isinstance(code, str) and CODE.fullmatch(code) else "SUBMIT_REJECTED",
        "统一 API 未接受提交；请检查状态码、绑定与权限。",
        response.status_code,
    )


def submit_run(
    client: httpx.Client, *, tenant: str, project: str, workspace: str, design_id: str,
    request: RunCreateRequest, idempotency_key: str,
) -> RunCreateView:
    if not all(SCOPE_ID_PATTERN.fullmatch(part) for part in (tenant, project, workspace)):
        raise SubmissionError("INVALID_SCOPE", "必须显式提供合法的 tenant、project、workspace ID。")
    if not ID.fullmatch(design_id) or not KEY.fullmatch(idempotency_key):
        raise SubmissionError("INVALID_REQUEST", "Design ID 或幂等键格式错误。")
    if request.design_revision_id is None:
        raise SubmissionError("DESIGN_BINDING_REQUIRED", "请先提交草稿，再显式提供 Revision ID。")
    path = f"/api/v3/workspaces/{tenant}/{project}/{workspace}/designs/{design_id}/runs"
    try:
        response = client.post(
            path, json=request.model_dump(mode="json", exclude_none=True),
            headers={"Idempotency-Key": idempotency_key}, follow_redirects=False,
        )
    except httpx.RequestError:
        raise SubmissionError("SUBMIT_UNCONFIRMED", "提交结果未确认；排查后可用原幂等键和相同输入重试。") from None
    if response.status_code not in (200, 202):
        raise _failure(response)
    try:
        result = RunCreateView.model_validate_json(response.content)
    except ValidationError:
        raise SubmissionError("INVALID_SUBMIT_RESPONSE", "统一 API 没有返回可校验的 Run。") from None
    run = result.run
    if (run.scope.tenant, run.scope.project, run.scope.workspace, run.design_id, run.design_revision_id,
        run.workflow_id, run.workflow_version, result.created) != (
        tenant, project, workspace, design_id, request.design_revision_id, request.profile,
        request.profile_version, response.status_code == 202,
    ):
        raise SubmissionError("INVALID_SUBMIT_RESPONSE", "返回的 Run 与请求身份或提交状态不一致。")
    return result


def _server_url(value: str) -> httpx.URL:
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise SubmissionError("INVALID_API_URL", "API 地址必须是合法的服务源地址。") from None
    secure = url.scheme == "https" or (
        url.scheme == "http" and url.host in {"127.0.0.1", "::1", "localhost"}
    )
    if not secure or not url.host or url.userinfo or url.raw_path != b"/" or url.fragment or "#" in value:
        raise SubmissionError("INVALID_API_URL", "请提供 HTTPS 服务源地址；仅回环地址允许 HTTP。")
    return url


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="在指定工作区为已提交的 Revision 创建统一 Run。")
    parser.add_argument("--api-url", required=True, help="v3 服务源地址，例如 http://127.0.0.1:8000")
    for field in ("tenant", "project", "workspace", "design-id", "revision-id", "idempotency-key", "profile"):
        parser.add_argument(f"--{field}", required=True)
    parser.add_argument("--profile-version", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        url = _server_url(args.api_url)
        token = os.environ.get(TOKEN_ENV, "")
        if not re.fullmatch(r"[!-~]{1,512}", token):
            raise SubmissionError("SERVICE_TOKEN_REQUIRED", f"请通过环境变量 {TOKEN_ENV} 提供有效的工作区服务令牌。")
        request = RunCreateRequest(
            design_revision_id=args.revision_id, profile=args.profile, profile_version=args.profile_version,
        )
        with httpx.Client(
            base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=15, trust_env=False,
        ) as client:
            result = submit_run(
                client, tenant=args.tenant, project=args.project, workspace=args.workspace, design_id=args.design_id,
                request=request, idempotency_key=args.idempotency_key,
            )
    except (SubmissionError, ValidationError) as exc:
        error = (exc if isinstance(exc, SubmissionError) else
                 SubmissionError("INVALID_REQUEST", "Revision ID、Profile 或 Profile 版本格式不合法。"))
        print(json.dumps({"code": error.code, "message": str(error), "http_status": error.status},
                         ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({
        "run_id": result.run.run_id, "design_revision_id": result.run.design_revision_id,
        "state": result.run.state, "created": result.created,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
