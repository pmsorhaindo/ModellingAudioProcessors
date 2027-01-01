"""pytest-xdist support for the whole suite:  python -m pytest -q -n auto --dist loadgroup

A module-scoped fixture that runs the stage for a minute (test_dk6as6_validation.py's `res`, one per case) is set up
again in every worker that gets one of its tests. So tests that share a module-scoped fixture value go to one worker,
as one group per value; every other test is its own unit and fills the idle workers. Without -n this file does nothing.
"""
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
