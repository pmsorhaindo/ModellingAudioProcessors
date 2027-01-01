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
    assert not [n for n in os.listdir(tree / "cache") if n.startswith(B._TMP)]


def test_empty_setting_turns_the_cache_off(tree, monkeypatch):
    monkeypatch.setenv("DKCORE_BUILD_CACHE", "")
    assert _fresh()[0] != _fresh()[0]
    assert not (tree / "cache").exists()


def _age(path, days=B.CACHE_DAYS + 1):
    t = B.time.time() - days * 86400
    os.utime(path, (t, t))


def test_failed_uncached_compile_is_not_remembered(tree, monkeypatch):
    monkeypatch.setenv("DKCORE_BUILD_CACHE", "")
    (tree / "value.h").write_text("not C++\n")
    with pytest.raises(subprocess.CalledProcessError):
        B.build(name="prog")
    (tree / "value.h").write_text("inline int value() { return 4; }\n")
    exe = B.build(name="prog")                                    # same process, memo not cleared
    assert subprocess.run([exe], capture_output=True, text=True, check=True).stdout == "4"


def test_deleted_executable_is_built_again(tree):
    exe, _ = _fresh()
    B.shutil.rmtree(os.path.dirname(exe))
    assert B.build(name="prog") == exe and os.path.isfile(exe)    # memo not cleared


def test_edit_during_compile_is_not_stored_under_the_old_key(tree, monkeypatch):
    run = B._run

    def edit_then_run(cmd):                                       # the header changes after the key was taken
        if "-o" in cmd and (tree / "value.h").read_text().endswith("1; }\n"):
            (tree / "value.h").write_text("inline int value() { return 2; }\n")
        return run(cmd)
    monkeypatch.setattr(B, "_run", edit_then_run)
    assert _fresh()[1] == "2"
    monkeypatch.setattr(B, "_run", run)
    (tree / "value.h").write_text("inline int value() { return 1; }\n")
    assert _fresh()[1] == "1"                                     # not the executable built from the edit


def test_pruning_deletes_only_old_entries_of_its_own(tree):
    cache = tree / "cache"
    old_entry, _ = _fresh()
    old_entry = os.path.dirname(old_entry)
    kept, _ = _fresh(defines=("ADD=1",))
    foreign = {"notes.txt": None, "other-tool": "data", "x-" + "0" * 32: "not an executable", "y-" + "1" * 32: None}
    for n, inner in foreign.items():
        if inner is None:
            (cache / n).write_text("keep me")
        else:
            (cache / n).mkdir()
            (cache / n / "f").write_text(inner)
    (cache / "dkcore-tmp-killed").mkdir()
    for n in [*foreign, "dkcore-tmp-killed", os.path.basename(old_entry), os.path.basename(old_entry) + ".lock"]:
        _age(cache / n)
    _fresh(defines=("ADD=2",))                                    # a miss prunes
    left = set(os.listdir(cache))
    assert set(foreign) <= left and os.path.isfile(kept)
    assert not {os.path.basename(old_entry), os.path.basename(old_entry) + ".lock", "dkcore-tmp-killed"} & left
    assert not {n + ".lock" for n in foreign} & left              # no lock files made for names that aren't entries


def test_entry_in_use_by_another_process_is_not_pruned(tree):
    exe, _ = _fresh()
    entry = os.path.dirname(exe)
    _age(entry)
    holder = subprocess.Popen(                                    # e.g. between its existence check and its utime
        [sys.executable, "-c", "import fcntl, sys\nf = open(sys.argv[1], 'w')\nfcntl.flock(f, fcntl.LOCK_EX)\n"
         "print('held', flush=True)\nsys.stdin.read()", entry + ".lock"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline() == "held\n"
        _fresh(defines=("ADD=1",))
        assert os.path.isfile(exe)
    finally:
        holder.stdin.close()
        holder.wait()
    _fresh(defines=("ADD=2",))
    assert not os.path.exists(entry) and not os.path.exists(entry + ".lock")


def test_reusing_an_old_entry_keeps_it(tree):
    exe, _ = _fresh()
    _age(os.path.dirname(exe))
    assert _fresh() == (exe, "1")                                 # reused, so no longer old
    _fresh(defines=("ADD=1",))
    assert os.path.isfile(exe)
