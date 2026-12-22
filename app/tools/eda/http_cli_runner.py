"""Authenticated HTTP bridge for a fixed, sandboxed Cocotb/Verilator runner.

The bridge implements the existing seven-operation remote-provider contract. It
does not accept commands, Make targets, images, test code, or filesystem paths
from the caller. Only registered visible verification suites are executable.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from app.errors import ChipDesignError, SimulationResultError, ToolNotInstalledError
from app.models.enums import ArtifactKind
from app.models.rtl_bundle import BundleFile, BundleTextInput, RTLBundle, SourceText, text_bundle_digest
from app.runtime.isolation import eda_executor
from app.runtime.workspace import repository_root, scratch_root
from app.storage.artifact_store import ArtifactStore, sha256_of
from app.tools.eda.cocotb_runner import CocotbRunner
from app.tools.eda.profiles import profile_for_simulator
from app.tools.eda.remote_adapter import MAX_LOG_CHARS, SubmitRequest
from app.tools.eda.results_xml import assess_results_xml, validate_test_inventory
from app.verification.registry import managed_visible_suite
from app.verification.packages.catalog import select_parameters
from app.scheduling.unified_publication import remote_simulation_input_digest

_JOB_ID = re.compile(r"^cli-[0-9a-f]{32}$")
_JOB_DIR = re.compile(r"^cli-[0-9a-f]{32}$")
_MAX_REQUEST_BYTES = 9 * 1024 * 1024
_MAX_RESULT_BYTES = 2 * 1024 * 1024


class HTTPCLIRunner:
    """Runs registered simulation suites inside the project's Docker sandbox."""

    def __init__(self, *, env: dict[str, str] | None = None, max_workers: int = 1,
                 jobs_root: Path | None = None) -> None:
        if max_workers != 1:
            raise ValueError("HTTP CLI runner concurrency is fixed to one job")
        self._env = dict(os.environ if env is None else env)
        self._root = repository_root()
        self._jobs_root = jobs_root or scratch_root() / "http-cli-runner" / "jobs"
        if self._jobs_root.is_symlink():
            raise ValueError("HTTP CLI runner jobs directory cannot be a symlink")
        self._jobs_root.mkdir(parents=True, exist_ok=True)
        self._jobs_root.chmod(0o700)
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="eda-http-cli")
        self._jobs: dict[str, dict[str, Any]] = {}
        self._idempotency: dict[str, str] = {}
        self._futures: dict[str, Future[None]] = {}
        self._restore_jobs()

    def close(self, *, wait: bool = False) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=False)

    def dispatch(self, operation: str, payload: object) -> dict[str, object]:
        if operation == "discover":
            return self.discover()
        if operation == "submit":
            return self.submit(SubmitRequest.model_validate(payload))
        if operation in {"query", "cancel", "logs", "collect"}:
            remote_job_id = self._read_job_id(payload)
            if operation == "query":
                return self.query(remote_job_id)
            if operation == "cancel":
                return self.cancel(remote_job_id)
            if operation == "logs":
                return self.logs(remote_job_id)
            return self.collect(remote_job_id)
        if operation == "reconcile":
            if not isinstance(payload, dict):
                raise ValueError("reconcile request must be an object")
            key = payload.get("idempotency_key")
            identity = payload.get("attempt_identity")
            if not isinstance(key, str) or not isinstance(identity, str):
                raise ValueError("reconcile request lacks its attempt identity")
            return self.reconcile(key, identity)
        raise ValueError("unknown bridge operation")

    def discover(self) -> dict[str, object]:
        try:
            executor, plan = eda_executor(env=self._env, trusted=False)
            if not plan.sandboxed:
                return self._unavailable("Docker isolation is required")
            versions: dict[str, str] = {}
            for key in ("verilator.version", "cocotb.version", "make.version"):
                result = executor.run(key, timeout_s=30)
                if result.exit_code != 0 or result.timed_out or not result.combined_output.strip():
                    return self._unavailable(f"tool probe failed: {key}")
                versions[key] = self._first_line(result.combined_output, 32)
            # The managed image ships conda-forge's triplet-prefixed compiler.
            # Prefer the standard executable when present, then use the exact
            # registered fallback already supported by build.py and simulation.mk.
            compiler_error: str | None = None
            for key in ("cxx.version", "cxx.triplet.version"):
                try:
                    result = executor.run(key, timeout_s=30)
                except ToolNotInstalledError as exc:
                    compiler_error = getattr(exc, "code", type(exc).__name__)
                    continue
                if result.exit_code == 0 and not result.timed_out and result.combined_output.strip():
                    versions["cxx.version"] = self._first_line(result.combined_output, 32)
                    break
                compiler_error = f"tool probe failed: {key}"
            else:
                return self._unavailable(compiler_error or "C++ compiler is unavailable")
            version = (
                f"Verilator {versions['verilator.version']}; "
                f"Cocotb {versions['cocotb.version']}; "
                f"C++ {versions['cxx.version']}"
            )[:80]
            return {
                "reachable": True,
                "protocol_ok": True,
                "auth_ok": True,
                "vendor": "arbitrary",
                "protocol_version": "cda-http-cli-bridge/1",
                "license": "not_required",
                "tools": [{
                    "name": "verilator_cli_runner",
                    "version": version,
                    "adapter": "cocotb",
                    "parser": "results-xml",
                    "stages": ["simulation"],
                    "native_report": "results.xml",
                    "license": "not_required",
                }],
                "detail": "Docker-isolated Verilator and Cocotb versions were probed",
            }
        except (ChipDesignError, OSError, ValueError) as exc:
            return self._unavailable(getattr(exc, "code", type(exc).__name__))

    @staticmethod
    def _unavailable(detail: str) -> dict[str, object]:
        lowered = detail.lower()
        return {
            "reachable": True,
            "protocol_ok": True,
            "auth_ok": True,
            "vendor": "arbitrary",
            "license": "not_reported",
            "not_installed": any(item in lowered for item in ("not installed", "not_installed")),
            "tools": [],
            "detail": detail[:500],
        }

    def submit(self, request: SubmitRequest) -> dict[str, object]:
        self._validate_submission(request)
        payload = request.model_dump(mode="json")
        request_digest = self._digest_json(payload)
        with self._lock:
            existing = self._idempotency.get(request.idempotency_key)
            if existing is not None:
                record = self._load_record(existing)
                if record.get("request_digest") != request_digest:
                    raise ValueError("idempotency key is already bound to different inputs")
                if record.get("attempt_identity") != request.attempt_identity:
                    raise ValueError("idempotency key is already bound to another attempt")
                return {
                    "remote_job_id": existing,
                    "attempt_identity": request.attempt_identity,
                    "detail": "Existing idempotent job returned",
                }
            remote_job_id = f"cli-{uuid4().hex}"
            directory = self._job_dir(remote_job_id)
            directory.mkdir(mode=0o700)
            self._write_json(directory / "request.json", payload)
            record: dict[str, Any] = {
                "schema_version": 1,
                "remote_job_id": remote_job_id,
                "idempotency_key": request.idempotency_key,
                "attempt_identity": request.attempt_identity,
                "input_digest": request.input_digest,
                "request_digest": request_digest,
                "state": "queued",
                "exit_code": None,
                "native_report": None,
                "native_report_checksum": None,
                "detail": "Queued for the Docker-isolated CLI runner",
                "created_at": datetime.now(UTC).isoformat(),
            }
            self._write_json(directory / "state.json", record)
            self._jobs[remote_job_id] = record
            self._idempotency[request.idempotency_key] = remote_job_id
            self._queue_locked(remote_job_id)
        return {
            "remote_job_id": remote_job_id,
            "attempt_identity": request.attempt_identity,
            "detail": "Accepted by the Docker-isolated CLI runner",
        }

    def query(self, remote_job_id: str) -> dict[str, object]:
        record = self._load_record(remote_job_id)
        return {
            "state": record["state"],
            "exit_code": record.get("exit_code"),
            "native_report": record.get("native_report"),
            "native_report_checksum": record.get("native_report_checksum"),
            "detail": record.get("detail", ""),
        }

    def cancel(self, remote_job_id: str) -> dict[str, object]:
        with self._lock:
            record = self._load_record(remote_job_id)
            if record["state"] == "queued":
                future = self._futures.get(remote_job_id)
                if future is not None and future.cancel():
                    record = {**record, "state": "canceled", "detail": "Canceled before process start"}
                    self._store_record(remote_job_id, record)
                    return {"cancelled": True, "detail": record["detail"]}
            return {"cancelled": False, "detail": "Active CLI processes run to their configured timeout"}

    def logs(self, remote_job_id: str) -> dict[str, object]:
        path = self._job_dir(remote_job_id) / "runner.log"
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        return {"text": text[-MAX_LOG_CHARS:], "detail": "Recorded CLI output"}

    def collect(self, remote_job_id: str) -> dict[str, object]:
        record = self._load_record(remote_job_id)
        if record["state"] != "succeeded" or record.get("native_report") != "results.xml":
            raise ValueError("verified results.xml is not available for this job")
        path = self._job_dir(remote_job_id) / "results.xml"
        data = path.read_bytes()
        if sha256_of(data) != record.get("native_report_checksum") or not 0 < len(data) <= _MAX_RESULT_BYTES:
            raise ValueError("runner result checksum or size changed")
        return {
            "input_digest": record["input_digest"],
            "files": [{
                "name": "results.xml",
                "content": data.decode("utf-8"),
                "checksum": sha256_of(data),
                "media_type": "application/xml",
            }],
        }

    def reconcile(self, idempotency_key: str, attempt_identity: str) -> dict[str, object]:
        with self._lock:
            remote_job_id = self._idempotency.get(idempotency_key)
            if remote_job_id is None:
                return {"jobs": [], "reconciled": True, "detail": "No job exists for this key"}
            record = self._load_record(remote_job_id)
            if record.get("attempt_identity") != attempt_identity:
                return {"jobs": [], "reconciled": True, "detail": "No job matches this attempt"}
            job: dict[str, object] = {
                "remote_job_id": remote_job_id,
                "attempt_identity": record["attempt_identity"],
                "state": record["state"],
                "exit_code": record.get("exit_code"),
                "native_report": record.get("native_report"),
                "native_report_checksum": record.get("native_report_checksum"),
                "detail": record.get("detail", ""),
            }
            return {"jobs": [job], "reconciled": True, "detail": "Attempt identity matched"}

    def _validate_submission(self, request: SubmitRequest) -> dict[str, int]:
        if request.expected_tests is None or request.verification_entry_file is None:
            raise ValueError("registered visible suite and expected test count are required")
        if not request.files or len(request.files) > 32:
            raise ValueError("RTL source inventory is empty or exceeds the registered limit")
        if sum(len(text.encode("utf-8")) for _, text in request.files) > 8 * 1024 * 1024:
            raise ValueError("RTL source bundle exceeds 8 MiB")
        sources = tuple(
            SourceText(
                path=path,
                role="header" if Path(path).suffix.lower() in {".svh", ".vh"} else "source",
                text=text,
            )
            for path, text in request.files
        )
        # Only the registered legacy configuration is supported. Reconstruct it
        # from the trusted registry and verify it against BOTH sender digests.
        parameters = select_parameters(request.top, "legacy", None)
        bundle = BundleTextInput(
            top=request.top, entry_file=request.entry_file, files=sources,
            include_dirs=(".",), parameters=parameters,
        )
        if text_bundle_digest(bundle.model_dump(mode="json")) != request.bundle_digest:
            raise ValueError("RTL bundle digest does not match its submitted files")
        if remote_simulation_input_digest(
            bundle,
            verification_digest=request.verification_digest,
            expected_tests=request.expected_tests,
        ) != request.input_digest:
            raise ValueError("remote simulation input digest does not match the pinned inputs")

        makefile, suite = managed_visible_suite(request.top, root=self._root)
        if request.expected_tests != suite.expected_tests or request.verification_entry_file != suite.path:
            raise ValueError("requested tests do not match the registered visible suite")
        manifest = {path: (role, checksum) for path, role, checksum in request.verification_assets}
        if set(manifest) != {makefile, suite.path}:
            raise ValueError("pinned verification manifest is outside the registered suite")
        if manifest[suite.path][0] != "testbench" or manifest[makefile][0] != "support":
            raise ValueError("pinned verification roles do not match the registered suite")
        observed_protected: dict[str, str] = {}
        for path, (_role, checksum) in manifest.items():
            source = (self._root / path).resolve()
            if not source.is_relative_to(self._root) or not source.is_file() or source.is_symlink():
                raise ValueError("registered verification file is missing or outside the repository")
            if sha256_of(source.read_bytes()) != checksum:
                raise ValueError("registered verification file changed after Plan publication")
            if path == suite.path:
                observed_protected[path] = checksum
        if text_bundle_digest(observed_protected) != request.verification_digest:
            raise ValueError("protected verification digest differs from the pinned manifest")
        return parameters

    def _execute(self, remote_job_id: str) -> None:
        record = self._load_record(remote_job_id)
        if record["state"] in {"canceled", "succeeded", "failed"}:
            return
        record = {**record, "state": "running", "detail": "Running in the Docker-isolated CLI runner",
                  "started_at": datetime.now(UTC).isoformat()}
        self._store_record(remote_job_id, record)
        started = datetime.now(UTC)
        directory = self._job_dir(remote_job_id)
        log_path = directory / "runner.log"
        try:
            payload = json.loads((directory / "request.json").read_text(encoding="utf-8"))
            request = SubmitRequest.model_validate(payload)
            parameters = self._validate_submission(request)
            executor, plan = eda_executor(env=self._env, trusted=False)
            if not plan.sandboxed:
                raise RuntimeError("Docker isolation is required for HTTP CLI jobs")
            run_id = self._run_id()
            store = ArtifactStore(directory / "artifacts")
            source_texts = tuple(
                SourceText(
                    path=path,
                    role="header" if Path(path).suffix.lower() in {".svh", ".vh"} else "source",
                    text=text,
                )
                for path, text in request.files
            )
            bundle_store = store
            source_refs = tuple(
                BundleFile(
                    path=item.path,
                    role=item.role,
                    artifact=bundle_store.put_bytes(
                        run_id=run_id,
                        name=f"rtl_{index}",
                        data=item.text.encode("utf-8"),
                        kind=ArtifactKind.RTL,
                        filename=Path(item.path).name,
                    ),
                )
                for index, item in enumerate(source_texts)
            )
            bundle = RTLBundle(
                top=request.top, entry_file=request.entry_file, files=source_refs,
                include_dirs=(".",), parameters=parameters,
            )
            makefile, suite = managed_visible_suite(request.top, root=self._root)
            testbench = (self._root / suite.path).resolve()
            runner = CocotbRunner(
                executor, store,
                example_dir=(self._root / makefile).parent,
                design=request.top,
                profile=profile_for_simulator("verilator"),
            )
            result = runner.run(
                run_id=run_id,
                bundle=bundle,
                testbench=str(testbench),
                expected_tests=request.expected_tests,
                timeout_s=request.timeout_s,
                verification_package="legacy",
                verification_files=(testbench,),
                verification_digest=request.verification_digest,
            )
            counts = assess_results_xml(result.results_path, expected_tests=request.expected_tests).counts
            if suite.test_ids:
                validate_test_inventory(result.results_path, suite=suite.module,
                                        expected_ids=suite.test_ids)
            data = result.results_path.read_bytes()
            if not 0 < len(data) <= _MAX_RESULT_BYTES:
                raise SimulationResultError("results.xml is empty or exceeds the bridge result limit")
            self._write_bytes(directory / "results.xml", data)
            log_text = (
                f"command_key={result.execution.command_key}\n"
                f"exit_code={result.execution.exit_code} timed_out={result.execution.timed_out}\n"
                f"duration_s={result.execution.duration_s:.3f}\n"
                f"tests={counts.tests} failures={counts.failures} skipped={counts.skipped}\n"
                f"===== stdout =====\n{result.execution.stdout}\n"
                f"===== stderr =====\n{result.execution.stderr}\n"
            )
            self._write_text(log_path, log_text[-MAX_LOG_CHARS:])
            record = {
                **record,
                "state": "succeeded",
                "exit_code": result.execution.exit_code,
                "native_report": "results.xml",
                "native_report_checksum": sha256_of(data),
                "tests": counts.tests,
                "failures": counts.failures,
                "skipped": counts.skipped,
                "duration_s": result.execution.duration_s,
                "isolation": "docker",
                "image": plan.image,
                "detail": "Real Cocotb results.xml collected; test verdict is determined by the API publisher",
                "finished_at": datetime.now(UTC).isoformat(),
            }
        except Exception as exc:  # A failed native execution must remain an explicit failed job.
            error = getattr(exc, "code", type(exc).__name__)
            self._write_text(log_path, f"runner_error={str(error)[:300]}\n")
            record = {
                **record,
                "state": "failed",
                "exit_code": None,
                "detail": str(error)[:300],
                "finished_at": datetime.now(UTC).isoformat(),
            }
        record["elapsed_s"] = max(0.0, (datetime.now(UTC) - started).total_seconds())
        self._store_record(remote_job_id, record)

    def _restore_jobs(self) -> None:
        for directory in sorted(self._jobs_root.iterdir()):
            if not _JOB_DIR.fullmatch(directory.name) or directory.is_symlink() or not directory.is_dir():
                continue
            state_path = directory / "state.json"
            request_path = directory / "request.json"
            if state_path.is_symlink() or request_path.is_symlink() or not state_path.is_file() or not request_path.is_file():
                continue
            try:
                record = json.loads(state_path.read_text(encoding="utf-8"))
                request = SubmitRequest.model_validate_json(request_path.read_bytes())
            except (OSError, ValueError, ValidationError):
                continue
            remote_job_id = directory.name
            if record.get("remote_job_id") != remote_job_id or record.get("request_digest") != self._digest_json(
                request.model_dump(mode="json")
            ):
                continue
            self._jobs[remote_job_id] = record
            self._idempotency[request.idempotency_key] = remote_job_id
            if record.get("state") == "running":
                # Losing the runner process is not proof its Docker job stopped.
                self._store_record(remote_job_id, {**record, "state": "unknown",
                    "detail": "Runner restarted during execution. Reconcile before retrying."})
            elif record.get("state") == "queued":
                record = {**record, "state": "queued", "detail": "Restored after runner restart"}
                self._store_record(remote_job_id, record)
                self._queue_locked(remote_job_id)

    def _queue_locked(self, remote_job_id: str) -> None:
        self._futures[remote_job_id] = self._executor.submit(self._execute, remote_job_id)

    def _load_record(self, remote_job_id: str) -> dict[str, Any]:
        if not _JOB_ID.fullmatch(remote_job_id):
            raise ValueError("invalid remote job id")
        with self._lock:
            if remote_job_id in self._jobs:
                return dict(self._jobs[remote_job_id])
            directory = self._job_dir(remote_job_id)
            path = directory / "state.json"
            if directory.is_symlink() or path.is_symlink() or not path.is_file():
                raise ValueError("remote job was not found")
            record = json.loads(path.read_text(encoding="utf-8"))
            self._jobs[remote_job_id] = record
            return dict(record)

    def _store_record(self, remote_job_id: str, record: dict[str, Any]) -> None:
        with self._lock:
            self._write_json(self._job_dir(remote_job_id) / "state.json", record)
            self._jobs[remote_job_id] = dict(record)

    def _job_dir(self, remote_job_id: str) -> Path:
        if not _JOB_ID.fullmatch(remote_job_id):
            raise ValueError("invalid remote job id")
        result = self._jobs_root / remote_job_id
        if result.parent.resolve() != self._jobs_root.resolve():
            raise ValueError("invalid job directory")
        return result

    def _read_job_id(self, payload: object) -> str:
        if not isinstance(payload, dict) or not isinstance(payload.get("remote_job_id"), str):
            raise ValueError("remote_job_id is required")
        value = payload["remote_job_id"]
        if not _JOB_ID.fullmatch(value):
            raise ValueError("invalid remote job id")
        return value

    @staticmethod
    def _digest_json(payload: object) -> str:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        return sha256_of(raw)

    @staticmethod
    def _run_id() -> str:
        now = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        return f"run-{now}-{uuid4().hex}"

    @staticmethod
    def _first_line(text: str, limit: int) -> str:
        return next((line.strip()[:limit] for line in text.splitlines() if line.strip()), "unknown")

    @staticmethod
    def _write_json(path: Path, value: object) -> None:
        raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        HTTPCLIRunner._write_bytes(path, raw)

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        HTTPCLIRunner._write_bytes(path, text.encode("utf-8"))

    @staticmethod
    def _write_bytes(path: Path, data: bytes) -> None:
        if path.parent.is_symlink():
            raise ValueError("runner output directory cannot be a symlink")
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            path.chmod(0o600)
        finally:
            temporary.unlink(missing_ok=True)


__all__ = ["HTTPCLIRunner"]
