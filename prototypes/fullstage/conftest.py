"""Says at the end of a test run which per-sample loop the DK stages ran (dk/kernel.py): the compiled one, or Python's
and why. Printed with -q too, so CI logs show it for each platform."""
import sys


def pytest_terminal_summary(terminalreporter):
    kernel = sys.modules.get("dk.kernel")
    if kernel is not None and sum(kernel.SAMPLES.values()):
        n = kernel.SAMPLES
        terminalreporter.write_line(f"DK stages: {kernel.status()}; {n['kernel']} internal samples compiled, "
                                    f"{n['python']} in Python (worker processes not counted)")
