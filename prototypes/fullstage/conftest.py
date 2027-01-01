"""pytest-xdist support for the whole suite:  python -m pytest -q -n auto --dist loadgroup

A module-scoped fixture that runs the stage for a minute (test_dk6as6_validation.py's `res`, one per case) is set up
again in every worker that gets one of its tests. So tests that share a module-scoped fixture value go to one worker,
as one group per value; every other test is its own unit and fills the idle workers. Without -n the grouping does
nothing.

It also says at the end of a test run which per-sample loop the DK stages ran (dk/kernel.py): the compiled one, or
Python's and why, with the samples of every xdist worker added up. Printed with -q too, so CI logs show it for each
platform.
"""
import re
import sys

import pytest


def fixture_group(item):
    """'<file>:<fixture>-<param index>,...' for a test using module-scoped fixtures of its own file, else None.
    No brackets in the name: xdist ignores a group whose name holds a "]"."""
    path = item.nodeid.split("::")[0]       # not item.location: some tests are imported from another file
    defs = item._fixtureinfo.name2fixturedefs
    names = sorted(n for n in item.fixturenames
                   if n in defs and defs[n][-1].scope == "module" and defs[n][-1].baseid.startswith(path))
    if not names:
        return None
    index = getattr(getattr(item, "callspec", None), "indices", {})
    return f"{path}:" + ",".join(f"{n}-{index.get(n, 0)}" for n in names)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    if not config.pluginmanager.hasplugin("xdist"):
        return
    for item in items:
        group = None if item.get_closest_marker("xdist_group") else fixture_group(item)
        if group:
            item.add_marker(pytest.mark.xdist_group(group))


# ---- which DK loop ran ----------------------------------------------------------------------------------------------
_KERNEL_REPORTS = []                        # (status line, {"kernel": n, "python": n}) per process that ran a DK stage


def _kernel_report():
    kernel = sys.modules.get("dk.kernel")
    if kernel is None or not sum(kernel.SAMPLES.values()):
        return None
    return kernel.status(), dict(kernel.SAMPLES)


def pytest_sessionfinish(session):
    workeroutput = getattr(session.config, "workeroutput", None)     # set in an xdist worker only
    if workeroutput is not None:
        workeroutput["dk_kernel"] = _kernel_report()


@pytest.hookimpl(optionalhook=True)
def pytest_testnodedown(node, error):
    report = getattr(node, "workeroutput", {}).get("dk_kernel")
    if report:
        _KERNEL_REPORTS.append(tuple(report))


def pytest_terminal_summary(terminalreporter):
    reports = list(_KERNEL_REPORTS)
    own = _kernel_report()
    if own:
        reports.append(own)
    if not reports:
        return
    n = {k: sum(r[1][k] for r in reports) for k in ("kernel", "python")}
    statuses = sorted({r[0] for r in reports})
    if len(statuses) > 1:                   # workers differ only in how many stage kinds they checked
        statuses = sorted({re.sub(r", \d+ stage kind.*checked", "", s) for s in statuses})
    where = f" over {len(reports)} processes" if len(reports) > 1 else ""
    terminalreporter.write_line(f"DK stages: {'; '.join(statuses)}; {n['kernel']} internal samples compiled, "
                                f"{n['python']} in Python{where}")
