"""Static lint receipt for the exact UTF-8 source bytes below. Never simulation evidence."""

LINT_COMMAND = "verilator --lint-only --no-timing -Wno-MULTITOP /src/*.sv"
LINT_OUTPUT = """- V e r i l a t i o n   R e p o r t: Verilator 5.050 2026-07-01 rev conda-forge build
- Verilator: Built from 0.480 MB sources in 19 modules, into 0.265 MB in 3 C++ files needing 0.000 MB
- Verilator: Walltime 0.179 s (elab=0.004, cvt=0.025, bld=0.000); cpu 0.056 s on 1 threads; allocated 28.898 MB"""
LINT_INPUTS = {
    "apb": "sha256:940cb9e72441ab3a7edb48408a3ff9bac8811c27b517bff772d3f4e59d517d06",
    "arbiter": "sha256:028eeb3109a6673f4a8ad186cd53dc63a2c400f77af021c4e66f0c05fc7476f6",
    "async_fifo": "sha256:f092bd0df8a49419814db7f2ed06d8cefea6f9f36bb0449b3e51a3193443f72f",
    "axi4_router": "sha256:ce3bbf231b6b9ee8778f25df7ed61c14e2468c9263c7f852cc2bf6c65f3c92d0",
    "axi_lite": "sha256:62592179e8cd6ae02e0954109e8a3e623b7cf3d112022b54f5536a00cfa0603a",
    "axi_lite_to_apb": "sha256:70280e49ea0ec7e22f7fd84582d1bc98d2ce1ceaccd04e1a05bb786dac840391",
    "dma_copy": "sha256:108dbfc12d79c957cbc38bbe4a6dca0f71e84b40f29ed0732ca6b3b14c70b62b",
    "dual_port_ram": "sha256:2503ac1bf3e86739c0b1e9b59e80e59ea9149714587cd0fa802888685d8a0754",
    "ecc_ram": "sha256:a6d8de4fda37125aa9a76da0b06b4feca955d461f9bc49870e32d458d5fe2b2f",
    "fifo": "sha256:f14bb4daaefaca3a15cccb7a57a13fd0955a0c9ed07c7893cecd5ccb64beb6a4",
    "gpio": "sha256:8844e266229c59f09c86377dc1465e09aac19d230865f4fde78ca0cd8fc626c0",
    "i2c_write": "sha256:913454fd75124738e2507d65dbc52f725fae9df6bb170999c41b5a77bca708ab",
    "irq_ctrl": "sha256:60f34b20208bfd87f72d347c62555f6405a51973f3bb59234f136d4516ea6f02",
    "pwm": "sha256:e4c92de99c7acafb49b170603308584e0f48ca3809a2f7f3d7c66eff16ea4830",
    "spi": "sha256:80935a76545067ca8dbfb518ddf9fc20d8ac3801c374297e443105e77c35f6fe",
    "spi_flash_read": "sha256:35118d20b09d08ce48fa74619f061ccd0d7f4daa67505b522c83b1b3187736e7",
    "timer": "sha256:30414580cf3acf48430e0e497ae6a95b03071beadbb78183f004a65b6836b343",
    "uart": "sha256:4e2d08b5dff8c5a0327c15dcf7a184107063f8d01b00e96f311173cdc28dcce3",
}
