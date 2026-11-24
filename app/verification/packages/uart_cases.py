"""UART 参数化六组公开场景，16 与868 配置分别真实运行。"""
from __future__ import annotations

import random
from itertools import product
from typing import Any

from app.verification.packages.collector import collector_for
from app.verification.packages.drivers import CycleBench, execution_configuration, pattern_values
from app.verification.packages.uart_model import UartModel, frame_bits


def bench(dut: Any) -> CycleBench:
    bit_cycles = execution_configuration("uart")["parameters"]["BIT_CYCLES"]
    return CycleBench(dut, model=UartModel(bit_cycles), clock="clk",
                      inputs={"rst": 1, "tx_start": 0, "tx_data": 0, "parity_en": 0, "parity_odd": 0, "rx": 1},
                      outputs=("tx", "tx_busy", "rx_data", "rx_valid", "parity_error", "framing_error"))


async def reset(b: CycleBench) -> None:
    await b.step(rst=1, tx_start=0, rx=1)
    await b.step(rst=0, tx_start=0, rx=1)


async def frame(b: CycleBench, *, data: int, parity: str = "none", direction: str = "duplex",
                error: str = "none", offset: str = "nominal", mutate: bool = False,
                busy_phase: str | None = None, reset_phase: str | None = None,
                trailing_idle: bool = True) -> tuple[int, dict[str, int]]:
    enabled, odd = int(parity != "none"), int(parity == "odd")
    transmit, receive = direction in {"tx", "duplex"}, direction in {"rx", "duplex"}
    bits = list(frame_bits(data, enabled, odd))
    if error in {"parity", "both"}:
        if not enabled:
            raise ValueError("奇偶错误需要已使能的登记模式")
        bits[-2] ^= 1
    if error in {"framing", "both"}:
        bits[-1] = 0
    bit_cycles = b.model.bit_cycles
    schedule = []
    for index, bit in enumerate(bits):
        variation = (1 if index % 2 == 0 else -1) * {"early": -1, "nominal": 0, "late": 1}[offset]
        schedule.extend([bit] * (bit_cycles + variation))
    at = {"idle": 0, "start": 1, "data": 4 * bit_cycles, "parity": 9 * bit_cycles, "stop": 10 * bit_cycles}
    injection = at.get(busy_phase or "", -1)
    abort = at.get(reset_phase or "", -1)
    pulses = {"rx_valid": 0, "parity_error": 0, "framing_error": 0}
    event = b.cycle, b.sample()
    for cycle in range(max(len(schedule), len(bits) * bit_cycles)):
        changes = {"rst": int(cycle == abort), "tx_start": int(transmit and cycle == 0 or cycle == injection),
                   "tx_data": data if not mutate or cycle < bit_cycles * 2 else data ^ 255,
                   "parity_en": enabled if not mutate or cycle < bit_cycles * 2 else 1 - enabled,
                   "parity_odd": odd if not mutate or cycle < bit_cycles * 2 else 1 - odd,
                   "rx": schedule[cycle] if receive and cycle < len(schedule) else 1}
        observed = await b.step(**changes)
        for key in pulses:
            pulses[key] += observed[key]
        if any(observed[key] for key in pulses) or (
            transmit and not receive and (cycle == injection or busy_phase is None)
        ):
            event = b.cycle, dict(observed)
        if cycle == abort:
            assert observed == {
                "tx": 1, "tx_busy": 0, "rx_data": 0,
                "rx_valid": 0, "parity_error": 0, "framing_error": 0,
            }
            reset_event = b.cycle, dict(observed)
            await b.idle(bit_cycles * 2, rst=0, tx_start=0, rx=1)
            return reset_event
    if trailing_idle:
        for _ in range(6):
            observed = await b.step(tx_start=0, rx=1)
            for key in pulses:
                pulses[key] += observed[key]
            if any(observed[key] for key in pulses):
                event = b.cycle, observed
        assert b.sample()["tx_busy"] == 0
    if receive:
        assert pulses["rx_valid"] == int(error == "none"), "成功帧恰好一个 valid，错误帧不得 valid"
        assert pulses["parity_error"] == int(error in {"parity", "both"})
        assert pulses["framing_error"] == int(error in {"framing", "both"})
    return event


async def run_scene(dut: Any, scene_id: str) -> None:
    b = bench(dut)
    rng = random.Random(execution_configuration("uart")["seed"] ^ 0x4179)
    collector = collector_for("uart")
    collector.begin(scene_id)
    scene = collector.manifest.scene(scene_id)
    names = tuple(scene.bin_axes)
    for values in product(*(scene.bin_axes[name] for name in names)):
        axes = dict(zip(names, values, strict=False))
        await reset(b)
        data = rng.randrange(256)
        if scene_id == "data":
            event = b.cycle, b.sample()
            for data in pattern_values(axes["pattern"], 8, 8, rng):
                event = await frame(b, data=data, parity=axes["parity"])
        elif scene_id == "boundary":
            await frame(b, data=data ^ 255, parity=axes["parity"], direction="rx")
            previous = b.sample()["rx_data"]
            event = await frame(
                b, data=data, parity=axes["parity"], direction="rx",
                error=axes["error"], offset=axes["offset"])
            if axes["error"] != "none":
                assert b.sample()["rx_data"] == previous
        elif scene_id == "timing":
            traffic = axes["traffic"]
            if traffic == "short_start":
                await b.idle(max(1, b.model.bit_cycles // 4), tx_start=0, rx=0)
                await b.idle(b.model.bit_cycles * 2, rx=1)
                assert b.sample()["rx_data"] == 0 and b.sample()["rx_valid"] == 0
                event = await frame(b, data=data, direction="rx", offset=axes["offset"])
            elif traffic == "back_to_back":
                await frame(b, data=data, direction="rx", offset=axes["offset"], trailing_idle=False)
                event = await frame(b, data=data ^ 255, direction="rx", offset=axes["offset"])
            else:
                event = await frame(b, data=data, direction="duplex", offset=axes["offset"])
        elif scene_id == "backpressure":
            event = await frame(b, data=data, parity="odd", direction="tx", busy_phase=axes["phase"])
            await b.idle(12 * b.model.bit_cycles, tx_start=0)
            assert b.sample()["tx_busy"] == 0 and b.sample()["tx"] == 1
        elif scene_id == "configuration":
            event = await frame(b, data=data, parity=axes["parity"], direction=axes["direction"], mutate=True)
        elif scene_id == "reset":
            event = await frame(b, data=data, parity="even", direction=axes["direction"], reset_phase=axes["phase"])
            await reset(b)
            await frame(b, data=data ^ 255, parity="even", direction=axes["direction"])
        else:
            raise ValueError("UART 场景未登记")
        collector.observe(axes=axes, cycle=event[0], observed=event[1])
    collector.end()
