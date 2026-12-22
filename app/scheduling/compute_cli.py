"""Launch one scope-bound unified worker through an operator-approved scheduler."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

from app.errors import ChipDesignError, ConfigurationError
from app.runtime.env import ENV_FILE_NAME, env_file_path, load_env_file
from app.runtime.process import ProcessExecutor
from app.runtime.whitelist import CommandRegistry, CommandSpec
from app.runtime.workspace import repository_root
from app.scheduling.compute import ComputeBinding, load_bindings


def launch_spec(binding: ComputeBinding, *, gateway: bool = False) -> CommandSpec | None:
    """All tokens are fixed by local policy. No request, path or script is interpolated."""
    binding.require_ready()
    identity = (binding.environment.environment_id, binding.fingerprint)
    worker = ("cda-compute", "claim", *identity)
    if binding.ssh_alias and not gateway:
        return CommandSpec("compute.ssh", "ssh", fixed_args=(
            "-T", "-n", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
            "-oClearAllForwardings=yes", "-oForwardAgent=no", "-oForwardX11=no",
            "-oConnectTimeout=15", binding.ssh_alias, "cda-compute", "accept", *identity,
        ))
    if binding.scheduler == "direct":
        return None
    queue = binding.queue
    if not queue:
        raise ConfigurationError("No compute queue configured")
    cores = str(binding.cpus)
    mib = binding.memory_mib
    minutes = binding.wall_minutes
    if binding.scheduler == "slurm":
        reservation = (f"--licenses={binding.license_feature}:1",) if binding.license_feature else ()
        return CommandSpec("compute.slurm", "srun", fixed_args=(
            "--nodes=1", "--ntasks=1", "--kill-on-bad-exit=1", f"--partition={queue}",
            f"--cpus-per-task={cores}", f"--mem={mib}M", f"--time={minutes}",
            f"--immediate={binding.wait_s}", *reservation, *worker,
        ))
    if binding.scheduler == "lsf":
        return CommandSpec("compute.lsf", "bsub", fixed_args=(
            "-K", "-q", queue, "-n", cores, "-W", str(minutes), "-R",
            f"span[hosts=1] rusage[mem={(mib + binding.cpus - 1) // binding.cpus}]", *worker,
        ))
    walltime = f"{minutes // 60:02}:{minutes % 60:02}:00"
    if binding.scheduler == "sge":
        return CommandSpec("compute.sge", "qsub", fixed_args=(
            "-sync", "y", "-b", "y", "-shell", "n", "-q", queue, "-pe", "smp", cores,
            "-l", f"h_rt={walltime},h_vmem={(mib + binding.cpus - 1) // binding.cpus}M", *worker,
        ))
    if binding.scheduler == "pbs":
        return CommandSpec("compute.pbs", "qsub", fixed_args=(
            "-W", "block=true", "-q", queue, "-l", f"select=1:ncpus={cores}:mem={mib}mb",
            "-l", f"walltime={walltime}", "--", *worker,
        ))
    raise ConfigurationError("Unsupported scheduler")


def run_slot(binding: ComputeBinding) -> int:
    """Use the existing scheduler, native parsers, publication and artifact store."""
    from app.scheduling.serve import build_unified_worker

    binding.require_ready()
    binding.require_node()
    env = binding.environment
    if env.runtime_type == "docker":
        os.environ["EDA_DOCKER_DIGEST"] = env.image_digest
    worker = build_unified_worker(
        workspace=tuple(binding.scope.split("/")), worker_id=f"compute-{uuid4().hex}",
        host_id=binding.host_id, capacity_cpus=binding.cpus, capacity_memory_mib=binding.memory_mib,
        image=env.image_digest if env.runtime_type == "docker" else env.pinned_reference,
        runtime=env.runtime_type,
        stage_kinds=binding.stages, max_job_seconds=binding.wall_minutes * 60 - 120,
    )
    try:
        job = worker.run_once()
        print(json.dumps({"environment": env.environment_id, "version": env.version,
                          "claimed": job is not None, "job_id": job.job_id if job else None,
                          "outcome": job.outcome if job else None}))
        return 0
    finally:
        worker.stop()


def dispatch(binding: ComputeBinding, action: str, fingerprint: str | None) -> int:
    binding.require_ready()
    if action not in {"dispatch", "accept", "claim"}:
        raise ConfigurationError("Unknown compute action")
    if action != "dispatch" and fingerprint != binding.fingerprint:
        raise ConfigurationError("Remote environment differs from the approved compute binding")
    if action == "claim":
        marker = {"slurm": "SLURM_JOB_ID", "lsf": "LSB_JOBID", "sge": "JOB_ID",
                  "pbs": "PBS_JOBID"}.get(binding.scheduler)
        if not marker or not os.environ.get(marker):
            raise ConfigurationError("Missing scheduler allocation")
        return run_slot(binding)
    spec = launch_spec(binding, gateway=action == "accept")
    if spec is None:
        return run_slot(binding)
    executor = ProcessExecutor(registry=CommandRegistry([spec]))
    result = executor.run(spec.key, timeout_s=binding.wall_minutes * 60 + binding.wait_s + 90)
    if result.timed_out or result.exit_code:
        # A broken transport cannot prove that a queued slot was canceled.
        print(json.dumps({"launch": "unconfirmed", "transport": spec.key, "exit_code": result.exit_code}),
              file=sys.stderr)
        return 1
    print(json.dumps({"launch": "finished", "transport": spec.key, "scope": binding.scope}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ChipDesign managed compute slots")
    parser.add_argument("action", choices=("inspect", "dispatch", "accept", "claim"))
    parser.add_argument("environment")
    parser.add_argument("fingerprint", nargs="?")
    args = parser.parse_args(argv)
    path = env_file_path(repository_root() / ENV_FILE_NAME)
    if path:
        load_env_file(path)
    try:
        config = Path(os.environ.get("CDA_COMPUTE_FILE", "~/.config/chipdesign/compute.json")).expanduser()
        binding = next((b for b in load_bindings(config) if b.environment.environment_id == args.environment), None)
        if binding is None:
            raise ConfigurationError("Unknown compute binding")
        if args.action == "inspect":
            print(binding.view().model_dump_json())
            return 0
        return dispatch(binding, args.action, args.fingerprint)
    except ChipDesignError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message[:240] if isinstance(
            exc, ConfigurationError) else "Compute launch failed"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
