"""Local Docker resource admission, pressure signals and bounded run telemetry."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re
import threading
import time

from app.errors import ChipDesignError
from app.observability.logging import get_logger
from app.runtime.process import ProcessExecutor

logger = get_logger("runtime.resource_guardian")
MIB = 1024 ** 2
CID = re.compile(r"[a-f0-9]{64}")
RESERVE_MIB = 512


@dataclass(frozen=True)
class MemoryShortfall:
    requested: int
    available: int

    def __str__(self) -> str:
        return (f"HOST_MEMORY_LOW requested={self.requested}MiB available={self.available}MiB "
                f"reserve={RESERVE_MIB}MiB")

    def event(self) -> dict[str, object]:
        return dict(finished=True, cause="host_memory_low", memory_limit_mib=self.requested,
                    available_mib=self.available, reserve_mib=RESERVE_MIB)


def capacity_block(request_mib: int) -> MemoryShortfall | None:
    """Check current host headroom in addition to scheduler quotas. Swap is not RAM."""
    try:
        info = Path("/proc/meminfo").read_text(encoding="ascii")
        free = int(next(line.split()[1] for line in info.splitlines()
                        if line.startswith("MemAvailable:"))) // 1024
    except (OSError, ValueError, StopIteration, IndexError):
        return None  # No local measurement. Existing scheduler limits still apply.
    if request_mib + RESERVE_MIB > free:
        return MemoryShortfall(request_mib, free)
    return None


@dataclass(frozen=True)
class Reading:
    used: int
    limit: int
    swap: int | None = None
    peak: int | None = None
    pressure: float | None = None
    hits: int | None = None
    kills: int | None = None
    cpu_us: int | None = None
    cpu_percent: float | None = None


def read_counters(raw: str) -> Reading:
    """Parse the fixed cat layout. Missing cgroup files fall back to Docker stats."""
    lines = raw.splitlines()
    fields = {parts[0]: parts[1] for line in lines[2:-2] if len(parts := line.split()) >= 2}
    pressure = float(fields["full"].removeprefix("avg10="))
    used, limit, swap, peak = (int(lines[i]) for i in (0, 1, -2, -1))
    if not 0 <= pressure <= 100 or min(used, swap, peak) < 0 or limit < MIB:
        raise ValueError("invalid cgroup counters")
    return Reading(used // MIB, limit // MIB, swap // MIB, peak // MIB, pressure,
                   int(fields["max"]), int(fields["oom_kill"]), int(fields["usage_usec"]))


class RiskWindow:
    """Estimate time to the memory limit only on sustained growth within one stage."""

    def __init__(self) -> None:
        self.points: deque[tuple[float, Reading]] = deque(maxlen=4)

    def observe(self, now: float, sample: Reading) -> dict[str, object]:
        if self.points and (not 0 < now - self.points[-1][0] <= 12
                            or self.points[-1][1].limit != sample.limit
                            or (self.points[-1][1].cpu_us is None) != (sample.cpu_us is None)):
            self.points.clear()
        cpu = sample.cpu_percent
        if self.points and sample.cpu_us is not None:
            then, last = self.points[-1]
            if last.cpu_us is not None and sample.cpu_us >= last.cpu_us and now > then:
                cpu = round((sample.cpu_us - last.cpu_us) / (now - then) / 10000, 1)
        self.points.append((now, sample))
        rows = list(self.points)
        elapsed = now - rows[0][0]
        eta = None
        if len(rows) == 4 and elapsed >= 5 and all(
            a.used < b.used for (_, a), (_, b) in zip(rows, rows[1:])
        ):
            growth = (sample.used - rows[0][1].used) / elapsed
            eta = round(max(0, sample.limit - sample.used) / growth)
        pressure = ((sample.pressure or 0) >= 1 or (sample.swap or 0) > (rows[0][1].swap or 0)
                    or (sample.hits or 0) > (rows[0][1].hits or 0))
        ratio = sample.used / max(1, sample.limit)
        if ratio >= .97 and pressure:
            risk = "critical"
        elif ratio >= .92 or (ratio >= .85 and pressure) or (eta is not None and eta <= 30):
            risk = "high"
        elif ratio >= .85 or (eta is not None and eta <= 90):
            risk = "warning"
        elif ratio >= .70:
            risk = "watch"
        else:
            risk = "normal"
        return dict(memory_used_mib=sample.used, memory_limit_mib=sample.limit,
                    memory_peak_mib=sample.peak, swap_mib=sample.swap, pressure_pct=sample.pressure,
                    limit_hits=sample.hits, oom_kills=sample.kills, cpu_percent=cpu, risk=risk,
                    seconds_to_limit=eta, source="cgroup_v2" if sample.cpu_us is not None else "docker_stats")


def _read(executor: ProcessExecutor, cid: str) -> Reading | None:
    result = executor.run("docker.memory", positionals=(cid,), timeout_s=2)
    if result.exit_code == 0:
        try:
            return read_counters(result.stdout)
        except (ValueError, KeyError, IndexError):
            logger.debug("Invalid memory counters")
    import json
    from app.sandbox.controller import _parse_stats

    stats = executor.run("docker.stats", positionals=(cid,), timeout_s=4)
    if stats.exit_code == 0:
        sample = _parse_stats(json.loads(stats.stdout), cid)
        if sample.memory_used_mib is not None and sample.memory_limit_mib:
            return Reading(sample.memory_used_mib, sample.memory_limit_mib, cpu_percent=sample.cpu_percent)
    return None


def _stamp(ns: int) -> str:
    return f"{ns // 10**9}.{ns % 10**9:09d}"


class ResourceGuardian:
    """One observer per execution. Never decides PASS or stops the observed tool."""

    def __init__(self, executor: ProcessExecutor, identity: str | Path,
                 publish: Callable[[dict[str, object]], None], timeout: float) -> None:
        self.executor = executor
        self.identity = identity
        self.publish = publish
        self.timeout = timeout
        self.start_ns = time.time_ns()
        self.start_clock = time.monotonic()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._watch, daemon=True, name="eda-resource-guardian")
        self.latest: dict[str, object] = {}
        self.peak = 0
        self.kills = 0

    def _cid(self) -> str | None:
        try:
            cid = (self.identity.read_text(encoding="ascii").strip()
                   if isinstance(self.identity, Path) else self.identity)
        except (OSError, ValueError):
            return None
        return cid if CID.fullmatch(cid) else None

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=7)

    def _send(self, data: dict[str, object]) -> None:
        try:
            self.publish(data)
        except Exception as exc:
            logger.warning("Resource telemetry unavailable", extra={"error_type": type(exc).__name__})

    def _watch(self) -> None:
        window = RiskWindow()
        while not self.stop.is_set():
            cid = self._cid()
            if cid is None:
                self.stop.wait(.2)
                continue
            try:
                reading = _read(self.executor, cid)
                if reading and not self.stop.is_set():
                    now = time.monotonic()
                    self.latest = window.observe(now, reading)
                    self.kills = max(self.kills, reading.kills or 0)
                    self.peak = max(self.peak, reading.used, reading.peak or 0)
                    self.latest["remaining_s"] = max(0, int(self.timeout - (now - self.start_clock)))
                    self._send(dict(self.latest))
            except (ChipDesignError, OSError, ValueError, TypeError, AttributeError):
                logger.debug("Container counters unavailable")
            self.stop.wait(2 if self.latest.get("risk") in ("high", "critical") else 4)

    def finish(self, *, failed: bool, timed_out: bool, inspected_oom: bool = False) -> str | None:
        """Use exact daemon identities even for a child killed under make or --rm."""
        if not self.stop.is_set():
            self.close()
        cid = self._cid()
        actions: set[str] = set()
        if cid and not timed_out and not inspected_oom and (failed or self.kills):
            try:
                events = self.executor.run("docker.resource_events", flags=(
                    f"--filter=container={cid}", f"--since={_stamp(self.start_ns - 10**9)}",
                    f"--until={_stamp(time.time_ns() + 10**9)}"), timeout_s=3)
                actions = {line.split()[1] for line in events.stdout.splitlines()
                           if len(line.split()) == 2 and line.split()[0] == cid}
            except (ChipDesignError, OSError, ValueError):
                logger.debug("Container events unavailable")
        cause = None
        if timed_out:
            cause = "timeout"
        elif inspected_oom or "oom" in actions or self.kills:
            cause = "oom"
        elif failed and "kill" in actions:
            cause = "interrupted"
        self._send({**self.latest, "finished": True, "cause": cause, "memory_peak_mib": self.peak or None,
                    "daemon_oom": "oom" in actions or inspected_oom, "daemon_kill": "kill" in actions})
        return cause
