"""TEMPORARY (issue #221 proof, removed before review): rerun the suite with the arithmetic of a runner without
AVX-512 (numpy's X86_V4 paths off, OpenBLAS Haswell kernel), which gives the failing CI runners' result bit for bit."""
import os
import subprocess
import sys

ENV = {"NPY_DISABLE_CPU_FEATURES": "X86_V4 AVX512_ICL AVX512_SPR", "OPENBLAS_CORETYPE": "Haswell"}


def pytest_terminal_summary(terminalreporter):
    if os.environ.get("NPY_DISABLE_CPU_FEATURES"):
        return
    cpu = [x for x in open("/proc/cpuinfo").read().splitlines() if x.startswith("model name")][:1]
    terminalreporter.write_line("PROOF221 " + " ".join(cpu))
    p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--noconftest"],
                       env=dict(os.environ, **ENV), capture_output=True, text=True)
    for line in p.stdout.splitlines():
        if "passed" in line or "failed" in line or line.startswith(("FAILED", "ERROR")):
            terminalreporter.write_line("PROOF221 emulated-no-AVX-512: " + line)
