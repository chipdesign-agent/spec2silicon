"""仅格式化与检查本轮明确列出的 Python 文件。"""
import subprocess
import sys

FILES = [
    "app/agent/physical_optimization.py",
    "app/api/v3/physical_optimization.py",
    "app/persistence/physical_optimization_schema.py",
    "app/tools/eda/physical_optimization_evidence.py",
    "app/tools/eda/physical_optimization_evaluation.py",
    *[f"app/verification/physical_optimization_{name}.py" for name in ("models", "store", "service", "worker")],
    "tests/unit/test_physical_optimization.py",
    "tests/integration/test_physical_optimization_mysql.py",
]
RUFF = ["/home/aw/.local/bin/uv", "tool", "run", "--offline", "ruff"]
subprocess.run([*RUFF, "check", "--select", "I,F", "--fix", *FILES], check=True)
subprocess.run([*RUFF, "format", *FILES], check=True)
sys.exit(subprocess.run([*RUFF, "check", *FILES]).returncode)
