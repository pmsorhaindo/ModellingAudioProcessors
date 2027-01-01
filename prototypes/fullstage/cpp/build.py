"""Compile a cpp/*.cpp harness (test_core, bench) with the project's warning flags. Standard library only, so that
cpp/bench.py runs without numpy / scipy. Used by cpp/validate_cpp.py, cpp/bench.py and cpp/tests.

Executables are kept between runs, and shared by processes running at once, in $DKCORE_BUILD_CACHE (default
~/.cache/dkcore-build; set it to "" to compile every time). The key is a hash of the preprocessed source, the command
and the compiler's version, so an edit to any header, flag or compiler compiles again. Entries unused for
CACHE_DAYS are deleted; nothing else in the directory is. There is no cache on Windows (no fcntl)."""
import contextlib
import hashlib
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
try:
    import fcntl
except ImportError:                                           # Windows: no locks, so no cache
    fcntl = None
HERE = os.path.dirname(os.path.abspath(__file__))

CXXFLAGS = ["-std=c++17", "-Wall", "-Wextra", "-pedantic", "-pthread"]


def compiler():
    """$CXX, else g++ / c++ / clang++ on PATH, else None."""
    for c in (os.environ.get("CXX"), "g++", "c++", "clang++"):
        if c and shutil.which(c):
            return shutil.which(c)
    return None


_BUILT = {}
CACHE_DAYS = 14
_ENTRY = re.compile(r"(?P<name>[A-Za-z0-9_]+)-[0-9a-f]{32}")      # how _cached() names an entry
_TMP = "dkcore-tmp-"


def cache_dir():
    d = os.environ.get("DKCORE_BUILD_CACHE")
    return os.path.join(os.path.expanduser("~"), ".cache", "dkcore-build") if d is None else d


def _run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def _key(cxx, compile_flags, src, link):
    """Everything the executable depends on: the source with every header expanded, the flags and the compiler."""
    h = hashlib.sha256()
    for part in (_run([cxx, *compile_flags, "-E", src]), _run([cxx, "--version"]), repr([cxx, *compile_flags, *link]),
                 platform.platform()):
        h.update(part.encode() + b"\0")
    return h.hexdigest()[:32]


@contextlib.contextmanager
def _lock(path, wait=True):
    """Hold path's lock (yields True), or yield False if wait is False and another process holds it. The lock file may
    be deleted by _prune() while held, so the lock only counts once it is on the file still at path."""
    while True:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                yield False
                return
            with contextlib.suppress(FileNotFoundError):
                if os.stat(path).st_ino == os.fstat(fd).st_ino:
                    yield True
                    return
        finally:
            os.close(fd)


def _stale(path, old):
    with contextlib.suppress(FileNotFoundError):
        return os.lstat(path).st_mtime < old
    return False


def _prune(root, keep):
    """Delete this cache's entries (and their locks) unused for CACHE_DAYS, and leftovers of killed compiles. Only
    what _cached() makes is touched (an entry is a directory holding its executable), so other files in a shared
    DKCORE_BUILD_CACHE survive. Each entry is removed under its lock and only if still unused, so a process that is
    reusing it keeps it."""
    old = time.time() - CACHE_DAYS * 86400
    for e in os.scandir(root):
        if e.name.startswith(_TMP):
            if e.is_dir(follow_symlinks=False) and _stale(e.path, old):
                shutil.rmtree(e.path, ignore_errors=True)
            continue
        is_lock = e.name.endswith(".lock")
        m = _ENTRY.fullmatch(e.name.removesuffix(".lock"))
        if not m or not _stale(e.path, old):
            continue
        entry = os.path.join(root, m.group(0))
        if entry == keep or (os.path.lexists(entry) if is_lock else not (
                e.is_dir(follow_symlinks=False) and os.path.isfile(os.path.join(entry, m.group("name"))))):
            continue                                          # a lock goes with its entry; not an entry of ours
        with _lock(entry + ".lock", wait=False) as mine:
            if not mine or (os.path.lexists(entry) if is_lock else not _stale(entry, old)):
                continue                                      # in use, or used since the scan
            shutil.rmtree(entry, ignore_errors=True)
            if not os.path.lexists(entry):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(entry + ".lock")


def _cached(root, name, compile_to, key_of):
    """The executable for key_of(), compiled into root unless it is there. It is published only if key_of() is the
    same after compiling, so a source edited mid-compile is compiled again rather than stored under the old key."""
    os.makedirs(root, mode=0o700, exist_ok=True)
    while True:
        entry = os.path.join(root, f"{name}-{key_of()}")
        exe = os.path.join(entry, name)
        with _lock(entry + ".lock"):
            if not os.path.isfile(exe):
                _prune(root, keep=entry)
                tmp = tempfile.mkdtemp(prefix=_TMP, dir=root)
                try:
                    compile_to(os.path.join(tmp, name))
                    if os.path.basename(entry) != f"{name}-{key_of()}":
                        continue                              # an input changed while compiling
                    shutil.rmtree(entry, ignore_errors=True)  # an entry without its executable, if any
                    os.rename(tmp, entry)                     # whole or not at all, with the .dSYM of a -g build
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
            os.utime(entry)                                   # in use: _prune() keeps it
            return exe


def build(flags=("-O2",), defines=(), name="test_core"):
    """Compile cpp/<name>.cpp with flags (cached per name, flags, defines); returns the executable's path."""
    memo = (name, tuple(flags), tuple(defines))
    if memo not in _BUILT or not os.path.isfile(_BUILT[memo]):
        cxx = compiler()
        if cxx is None:
            raise FileNotFoundError("no C++ compiler (set CXX)")
        src = os.path.join(HERE, name + ".cpp")
        link = (["-static-libstdc++", "-static-libgcc"]
                if platform.system() == "Linux" and "-fsanitize=thread" not in flags else [])
        compile_flags = [*CXXFLAGS, *flags, *(f"-D{d}" for d in defines)]

        def compile_to(exe):
            _run([cxx, *compile_flags, "-o", exe, src, *link])
        root = cache_dir()
        if root and fcntl:
            exe = _cached(root, name, compile_to, lambda: _key(cxx, compile_flags, src, link))
        else:
            exe = os.path.join(tempfile.mkdtemp(prefix="dkcore_"), name)
            compile_to(exe)
        _BUILT[memo] = exe
    return _BUILT[memo]
