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
    assert not [n for n in os.listdir(tree / "cache" / B._STORE) if n.startswith(B._TMP)]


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


@pytest.mark.parametrize("removed", ["entry", "store", "cache"])
def test_deleted_executable_is_built_again(tree, removed):
    exe, _ = _fresh()
    gone = {"entry": os.path.dirname(exe), "store": tree / "cache" / B._STORE, "cache": tree / "cache"}[removed]
    B.shutil.rmtree(gone)                                         # e.g. cleared by hand while a process runs
    assert B.build(name="prog") == exe and os.path.isfile(exe)    # memo not cleared
    assert (tree / "cache" / B._STORE / "CACHEDIR.TAG").read_text() == B._TAG


@pytest.mark.parametrize("restore", [False, True])
def test_edit_during_compile_is_not_stored_under_the_old_key(tree, monkeypatch, restore):
    """The header changes after the key was taken (and, with restore, changes back before the compile ends)."""
    run = B._run

    def edit_during(cmd):
        if "-o" not in cmd:
            return run(cmd)
        (tree / "value.h").write_text("inline int value() { return 2; }\n")
        try:
            return run(cmd)
        finally:
            if restore:
                (tree / "value.h").write_text("inline int value() { return 1; }\n")
    monkeypatch.setattr(B, "_run", edit_during)
    assert _fresh()[1] == "1"                                     # what was hashed is what was compiled
    monkeypatch.setattr(B, "_run", run)
    assert _fresh()[1] == ("1" if restore else "2")
    (tree / "value.h").write_text("inline int value() { return 1; }\n")
    assert _fresh()[1] == "1"


def test_pruning_deletes_only_old_entries_of_its_own(tree):
    cache = tree / "cache"
    store = cache / B._STORE
    old_entry, _ = _fresh()
    old_entry = os.path.dirname(old_entry)
    kept, _ = _fresh(defines=("ADD=1",))
    foreign = {"notes.txt": None, "other-tool": "data", "x-" + "0" * 32: "not an executable", "y-" + "1" * 32: None,
               "dkcore-tmp-theirs": "data", "prog-" + "2" * 32 + ".lock": None}
    for d in (cache, store):                                      # beside the store, and (unlikely) inside it
        for n, inner in foreign.items():
            if inner is None:
                (d / n).write_text("keep me")
            else:
                (d / n).mkdir()
                (d / n / "f").write_text(inner)
            _age(d / n)
    (cache / ("prog-" + "3" * 32)).mkdir()                        # looks like an entry, but outside the store
    (cache / ("prog-" + "3" * 32) / "prog").write_text("keep me")
    _age(cache / ("prog-" + "3" * 32))
    for n in [os.path.basename(old_entry), os.path.basename(old_entry) + ".lock"]:
        _age(store / n)
    _fresh(defines=("ADD=2",))                                    # a miss prunes
    assert set(os.listdir(cache)) == {*foreign, B._STORE, "prog-" + "3" * 32}
    assert os.path.isfile(kept) and not {os.path.basename(old_entry), os.path.basename(old_entry) + ".lock"} & set(
        os.listdir(store))
    assert {"notes.txt", "other-tool", "x-" + "0" * 32, "y-" + "1" * 32} <= set(os.listdir(store))
    assert not {n + ".lock" for n in foreign} & set(os.listdir(store))  # no lock files made for non-entries


def test_a_harnesses_directory_that_is_not_ours_is_left_alone(tree):
    store = tree / "cache" / B._STORE
    store.mkdir(parents=True)
    (store / "theirs").write_text("keep me")
    _age(store / "theirs")
    exe, out = _fresh()
    assert out == "1" and not exe.startswith(str(tree)) and os.listdir(store) == ["theirs"]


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


@pytest.mark.parametrize("memo", [False, True])
def test_reusing_an_old_entry_keeps_it(tree, memo):
    exe, _ = _fresh()
    entry = os.path.dirname(exe)
    _age(entry)
    assert (B.build(name="prog") if memo else _fresh()[0]) == exe  # reused, from the memo or the disk
    assert not B._stale(entry, B.time.time() - B.CACHE_DAYS * 86400)
    B._prune(os.path.dirname(entry), keep=None)                   # what another process's miss does
    assert subprocess.run([exe], capture_output=True, text=True, check=True).stdout == "1"
