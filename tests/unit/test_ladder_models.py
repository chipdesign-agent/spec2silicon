"""新设计参考模型的规范测试；不加载 RTL，不调用 EDA 工具。"""
from __future__ import annotations

import pytest

from app.models.reference.apb_model import ApbModel
from app.models.reference.async_fifo_model import AsyncFifoModel
from app.models.reference.axi_lite_model import AxiLiteModel
from app.models.reference.spi_model import SpiModel
from app.models.reference.uart_model import UartModel


def test_async_fifo_visibility_capacity_and_order() -> None:
    model = AsyncFifoModel(depth=4)
    for data in (0x19, 0xA2, 0x34, 0xF8, 0xEE):
        model.edge(write_edge=True, read_edge=False, wr_en=1, din=data)
    assert model.outputs() == {"full": 1, "empty": 1, "dout": 0}
    for expected_empty in (1, 1, 0):
        result = model.edge(write_edge=False, read_edge=True)
        assert result["empty"] == expected_empty
    for data in (0x19, 0xA2, 0x34, 0xF8):
        assert model.edge(write_edge=False, read_edge=True, rd_en=1)["dout"] == data
    assert model.edge(write_edge=False, read_edge=True, rd_en=1)["dout"] == 0xF8
    assert model.empty
    for expected_full in (1, 1, 0):
        result = model.edge(write_edge=True, read_edge=False)
        assert result["full"] == expected_full
    model.reset()
    assert model.outputs() == {"full": 0, "empty": 1, "dout": 0}


def test_async_fifo_simultaneous_empty_and_wraparound() -> None:
    model = AsyncFifoModel(depth=4)
    for data in range(40):
        result = model.edge(write_edge=True, read_edge=True, wr_en=1, rd_en=1, din=data)
        assert result["dout"] == max(data - 1, 0)
        for _ in range(3):
            model.edge(write_edge=False, read_edge=True)
        assert model.edge(write_edge=False, read_edge=True, rd_en=1)["dout"] == data
        for _ in range(3):
            model.edge(write_edge=True, read_edge=False)
    assert model.writes == model.reads == 40


@pytest.mark.parametrize("depth,width", [(0, 8), (2, 8), (6, 8), (16, 0)])
def test_async_fifo_invalid_parameters(depth: int, width: int) -> None:
    with pytest.raises(ValueError):
        AsyncFifoModel(depth, width)


def apb_transfer(model: ApbModel, address: int, **values: int) -> dict[str, int]:
    assert model.step(PSEL=1, PADDR=address, **values)["PREADY"] == 0
    assert model.step(PSEL=1, PENABLE=1, PADDR=address, **values)["PREADY"] == 0
    result = model.step(PSEL=1, PENABLE=1, PADDR=address, **values)
    assert result["PREADY"] == 1
    return result


def test_apb_strobes_readonly_irq_and_errors() -> None:
    model = ApbModel()
    apb_transfer(model, 8, PWRITE=1, PWDATA=0x12345678)
    apb_transfer(model, 8, PWRITE=1, PWDATA=0xAABBCCDD, PSTRB=5)
    assert apb_transfer(model, 8)["PRDATA"] == 0x12BB56DD
    apb_transfer(model, 4, PWRITE=1, PWDATA=0xFFFFFFFF)
    assert apb_transfer(model, 4)["PRDATA"] == 0
    model.step(irq_set=0xFFFF)
    apb_transfer(model, 12, PWRITE=1, PWDATA=0xFFFF, PSTRB=1, irq_set=1)
    assert apb_transfer(model, 12)["PRDATA"] == 0xFF01
    for address in (1, 16, 255):
        assert apb_transfer(model, address) == {"PREADY": 1, "PSLVERR": 1, "PRDATA": 0}
    model.step(PRESETn=0)
    assert all(value == 0 for value in model.registers.values())


def test_uart_bit_order_parity_and_errors() -> None:
    assert UartModel.encode(0x96) == (0, 0, 1, 1, 0, 1, 0, 0, 1, 1)
    for data in range(256):
        for parity, odd in ((False, False), (True, False), (True, True)):
            bits = UartModel.encode(data, parity=parity, odd=odd)
            frame = UartModel.decode(bits, parity=parity, odd=odd)
            assert frame.data == data and not frame.parity_error and not frame.framing_error
    bits = list(UartModel.encode(0x51, parity=True))
    bits[-2] ^= 1
    frame = UartModel.decode(tuple(bits), parity=True)
    assert frame.parity_error and frame.data is None and not frame.framing_error
    bits = list(UartModel.encode(0x12))
    bits[-1] = 0
    assert UartModel.decode(tuple(bits)).framing_error
    waveform = UartModel().waveform(0x96)
    assert len(waveform) == 8680
    assert waveform[868:1736] == (0,) * 868
    with pytest.raises(ValueError):
        UartModel(15)
    with pytest.raises(ValueError):
        UartModel.decode((1,) * 10)


@pytest.mark.parametrize("divider", [0, 1, 2, 7])
def test_spi_schedule_sampling_and_busy_request(divider: int) -> None:
    model = SpiModel()
    model.step(start=1, tx_data=0x96, clk_div=divider)
    half = max(1, divider)
    for cycle in range(16 * half):
        index = cycle // (2 * half)
        result = model.step(miso=(0xC3 >> (7 - index)) & 1,
                            start=1, tx_data=0, clk_div=31)
        assert result["busy"] == 1 and result["done"] == 0
        assert result["mosi"] == ((0x96 >> (7 - index)) & 1)
        assert result["sclk"] == (cycle // half) % 2
    assert model.outputs() == {
        "busy": 0, "cs_n": 1, "done": 1, "sclk": 0, "mosi": 0, "rx_data": 0xC3,
    }
    model.step()
    assert model.outputs()["done"] == 0
    model.step(start=1, tx_data=255)
    model.step(rst=1)
    assert model.outputs()["busy"] == model.outputs()["rx_data"] == 0


@pytest.mark.parametrize("address_first", [True, False])
def test_axi_independent_mailboxes_and_backpressure(address_first: bool) -> None:
    model = AxiLiteModel()
    write = dict(WVALID=1, WDATA=0xDEADBEEF, WSTRB=5)
    address = dict(AWVALID=1, AWADDR=8)
    first, second = (address, write) if address_first else (write, address)
    model.step(**first)
    for _ in range(8):
        result = model.step()
        assert result["BVALID"] == 0
        assert result["AWREADY" if address_first else "WREADY"] == 0
        assert result["WREADY" if address_first else "AWREADY"] == 1
    model.step(**second)
    model.step(ARVALID=1, ARADDR=8)
    for _ in range(9):
        result = model.step()
        assert result["BVALID"] == result["RVALID"] == 1
        assert result["RDATA"] == 0
        assert result["AWREADY"] == result["WREADY"] == result["ARREADY"] == 0
    model.step(BREADY=1, RREADY=1)
    model.step(ARVALID=1, ARADDR=8)
    assert model.step(RREADY=1)["RDATA"] == 0x00AD00EF
    model.step(AWVALID=1, AWADDR=3, WVALID=1, WDATA=0xFFFFFFFF)
    model.step()
    assert model.step(BREADY=1)["BRESP"] == 2
    model.step(ARVALID=1, ARADDR=3)
    result = model.step(RREADY=1)
    assert (result["RDATA"], result["RRESP"]) == (0, 2)
    model.step(AWVALID=1, AWADDR=0)
    model.step(ARESETn=0)
    assert all(value == 0 for value in model.registers.values())
    assert model.address is None and model.write is None
