"""Capture only a sanitized startup traceback for the isolated API."""
import re
import subprocess
import sys

proc = subprocess.Popen([sys.executable, "scratch/tools/serve_unified_isolated.py", "--host", "127.0.0.1",
    "--port", "8101", "--cpus", "2", "--memory-mib", "3072", "--suffix", "b3e9e489df33",
    "--keep-containers", "--keep-live"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT, text=True, start_new_session=True)
try:
    output, _ = proc.communicate(timeout=50)
except subprocess.TimeoutExpired:
    proc.terminate()
    output, _ = proc.communicate(timeout=45)
    print("Startup remained active for 50 seconds; stopped diagnostic process gracefully.")
else:
    print(f"Startup exit code {proc.returncode}")
    if "Traceback (most recent call last):" in output:
        trace = output[output.rfind("Traceback (most recent call last):"):]
        trace = re.sub(r"(?i)(password|secret|token|api[_-]?key)\s*[=:]\s*[^\s,;]+", r"\1=[redacted]", trace)
        print("\n".join(trace.splitlines()[:20]))
