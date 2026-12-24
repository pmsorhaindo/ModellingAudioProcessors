"""cpp/build.py's executable cache: reused when nothing changed, rebuilt when the source, a header or a flag did."""
import os
import subprocess
import sys
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from cpp import build as B  # noqa: E402 -- after the sys.path setup

pytestmark = pytest.mark.skipif(B.compiler() is None, reason="no C++ compiler (set CXX)")


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """A two-file program in place of cpp/, and an empty cache. Returns its directory."""
    (tmp_path / "value.h").write_text("inline int value() { return 1; }\n")
    (tmp_path / "prog.cpp").write_text('#include <cstdio>\n#include "value.h"\n#ifndef ADD\n#define ADD 0\n#endif\n'
                                       'int main() { std::printf("%d", value() + ADD); }\n')
    monkeypatch.setattr(B, "HERE", str(tmp_path))
    monkeypatch.setenv("DKCORE_BUILD_CACHE", str(tmp_path / "cache"))
    return tmp_path


def _fresh(**kw):
    """build() as a new process would see it: nothing memoised."""
    B._BUILT.clear()
    exe = B.build(name="prog", **kw)
    return exe, subprocess.run([exe], capture_output=True, text=True, check=True).stdout


@pytest.fixture(autouse=True)
def _restore_memo(monkeypatch):
    monkeypatch.setattr(B, "_BUILT", {})


def test_unchanged_source_is_not_compiled_again(tree):
    exe, out = _fresh()
    made = os.stat(exe).st_mtime_ns
    assert out == "1" and _fresh() == (exe, "1") and os.stat(exe).st_mtime_ns == made


def test_header_edit_flag_and_define_each_compile_again(tree):
    first, _ = _fresh()
    (tree / "value.h").write_text("inline int value() { return 2; }\n")
    edited, out = _fresh()
    assert out == "2" and edited != first
    assert _fresh(defines=("ADD=5",))[1] == "7"
    assert _fresh(flags=("-O1",))[0] != edited


def test_failed_compile_leaves_no_entry(tree):
    (tree / "value.h").write_text("not C++\n")
    with pytest.raises(subprocess.CalledProcessError):
        _fresh()
    (tree / "value.h").write_text("inline int value() { return 3; }\n")
    assert _fresh()[1] == "3"
    assert not [n for n in os.listdir(tree / "cache") if n.startswith("tmp_")]


def test_empty_setting_turns_the_cache_off(tree, monkeypatch):
    monkeypatch.setenv("DKCORE_BUILD_CACHE", "")
    assert _fresh()[0] != _fresh()[0]
    assert not (tree / "cache").exists()
