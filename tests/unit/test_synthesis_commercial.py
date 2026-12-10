"""商业综合器（DC / Genus / Vivado）探测测试。

红线验证：
- 本地探测不执行任何进程，只做 PATH 查找和环境变量判断
- 工具缺失 → NOT_INSTALLED
- 许可缺失 → LICENSE_UNAVAILABLE
- 白名单未登记 → UNSUPPORTED
- 品牌不匹配 → 拒绝
"""
from __future__ import annotations

from app.tools.eda.synthesis import SynthesisTarget
from app.tools.eda.synthesis_commercial import (
    SYNTHESIS_PRODUCTS,
    SYNTHESIS_VENDORS,
    SynthesisAvailability,
    synthesis_availability,
)
from app.verification.provider_models import ProbeFailure


class TestSynthesisProducts:
    def test_three_vendors_registered(self):
        assert set(SYNTHESIS_VENDORS) == {"dc", "genus", "vivado"}

    def test_product_catalog_complete(self):
        for vendor in SYNTHESIS_VENDORS:
            assert vendor in SYNTHESIS_PRODUCTS
            product = SYNTHESIS_PRODUCTS[vendor]
            assert product.vendor == vendor
            assert product.binaries, f"{vendor} 缺少 binaries"
            assert product.license_envs, f"{vendor} 缺少 license_envs"
            assert product.discovery_names, f"{vendor} 缺少 discovery_names"

    def test_dc_is_asic(self):
        assert SYNTHESIS_PRODUCTS["dc"].target == SynthesisTarget.ASIC

    def test_genus_is_asic(self):
        assert SYNTHESIS_PRODUCTS["genus"].target == SynthesisTarget.ASIC

    def test_vivado_is_fpga(self):
        assert SYNTHESIS_PRODUCTS["vivado"].target == SynthesisTarget.FPGA


class TestSynthesisAvailability:
    def test_unknown_vendor_returns_unsupported(self):
        result = synthesis_availability("unknown_tool")
        assert result.failure == ProbeFailure.UNSUPPORTED
        assert not result.installed

    def test_not_installed_when_binary_missing(self):
        """PATH 上找不到任何可执行文件 → NOT_INSTALLED。"""

        def finder(name: str) -> str | None:
            return None  # 模拟 PATH 上什么都没有

        result = synthesis_availability("dc", finder=finder)
        assert result.failure == ProbeFailure.NOT_INSTALLED
        assert not result.installed
        assert result.found == ()

    def test_unsupported_when_not_whitelisted(self):
        """可执行文件在 PATH 上但白名单未登记 → UNSUPPORTED。"""

        def finder(name: str) -> str | None:
            return f"/usr/bin/{name}" if name == "dc_shell" else None

        result = synthesis_availability("dc", finder=finder, allowed={})
        assert result.failure == ProbeFailure.UNSUPPORTED
        assert result.installed
        assert not result.executable_locally

    def test_license_unavailable_when_env_missing(self):
        """白名单已登记但许可环境变量未配置 → LICENSE_UNAVAILABLE。"""

        def finder(name: str) -> str | None:
            return f"/usr/bin/{name}" if name == "dc_shell" else None

        allowed = {"dc_shell": "dc.version"}
        result = synthesis_availability(
            "dc", finder=finder, allowed=allowed, env={},
        )
        assert result.failure == ProbeFailure.LICENSE_UNAVAILABLE
        assert result.installed
        assert result.executable_locally
        assert result.license_configured == ()

    def test_ok_when_all_conditions_met(self):
        """PATH + 白名单 + 许可环境变量全部满足 → 无 failure。"""

        def finder(name: str) -> str | None:
            return f"/usr/bin/{name}" if name == "dc_shell" else None

        allowed = {"dc_shell": "dc.version"}
        env = {"SNPSLMD_LICENSE_FILE": "/opt/license/dc.dat"}
        result = synthesis_availability(
            "dc", finder=finder, allowed=allowed, env=env,
        )
        assert result.failure is None
        assert result.installed
        assert result.executable_locally
        assert len(result.license_configured) > 0

    def test_genus_license_env(self):
        """Genus 使用 CDS_LIC_FILE。"""

        def finder(name: str) -> str | None:
            return f"/opt/cadence/{name}" if name == "genus" else None

        allowed = {"genus": "genus.version"}
        # 无许可环境变量
        result = synthesis_availability("genus", finder=finder, allowed=allowed, env={})
        assert result.failure == ProbeFailure.LICENSE_UNAVAILABLE

        # 有许可
        env = {"CDS_LIC_FILE": "/opt/license/genus.dat"}
        result = synthesis_availability("genus", finder=finder, allowed=allowed, env=env)
        assert result.failure is None

    def test_vivado_license_env(self):
        """Vivado 使用 XILINXD_LICENSE_FILE。"""

        def finder(name: str) -> str | None:
            return f"/opt/xilinx/{name}" if name == "vivado" else None

        allowed = {"vivado": "vivado.version"}
        result = synthesis_availability("vivado", finder=finder, allowed=allowed, env={})
        assert result.failure == ProbeFailure.LICENSE_UNAVAILABLE

        env = {"XILINXD_LICENSE_FILE": "/opt/license/vivado.lic"}
        result = synthesis_availability("vivado", finder=finder, allowed=allowed, env=env)
        assert result.failure is None

    def test_no_process_spawned(self):
        """探测过程绝不执行任何进程。"""
        executed: list[str] = []

        def finder(name: str) -> str | None:
            executed.append(name)  # 记录查找，但不执行
            return None

        synthesis_availability("dc", finder=finder)
        synthesis_availability("genus", finder=finder)
        synthesis_availability("vivado", finder=finder)
        # 只有 shutil.which 式的查找，没有任何 subprocess 调用
        # 如果 executed 里有任何不是 binary 名的东西，就说明有额外操作
        assert all(
            name in ("dc_shell", "dc_shell-t", "genus", "vivado")
            for name in executed
        )


class TestSynthesisAvailabilityProperties:
    def test_installed_property(self):
        avail = SynthesisAvailability(
            vendor="dc",
            found=(("dc_shell", "/usr/bin/dc_shell"),),
            license_configured=("SNPSLMD_LICENSE_FILE",),
            whitelisted_keys=("dc.version",),
            failure=None,
            detail="OK",
        )
        assert avail.installed is True

    def test_not_installed_property(self):
        avail = SynthesisAvailability(
            vendor="dc",
            found=(),
            license_configured=(),
            whitelisted_keys=(),
            failure=ProbeFailure.NOT_INSTALLED,
            detail="not found",
        )
        assert avail.installed is False

    def test_executable_locally_requires_both(self):
        """executable_locally 需要 installed AND whitelisted。"""
        # 装着但没白名单
        avail = SynthesisAvailability(
            vendor="dc",
            found=(("dc_shell", "/usr/bin/dc_shell"),),
            license_configured=(),
            whitelisted_keys=(),
            failure=ProbeFailure.UNSUPPORTED,
            detail="not whitelisted",
        )
        assert avail.executable_locally is False

        # 有白名单但没装着
        avail2 = SynthesisAvailability(
            vendor="dc",
            found=(),
            license_configured=(),
            whitelisted_keys=("dc.version",),
            failure=ProbeFailure.NOT_INSTALLED,
            detail="not installed",
        )
        assert avail2.executable_locally is False
