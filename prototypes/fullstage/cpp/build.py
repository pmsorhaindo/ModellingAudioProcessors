"""Compile a cpp/*.cpp harness (test_core, bench) with the project's warning flags. Standard library only, so that
cpp/bench.py runs without numpy / scipy. Used by cpp/validate_cpp.py, cpp/bench.py and cpp/tests.

Executables are kept between runs, and shared by processes running at once, in $DKCORE_BUILD_CACHE (default
~/.cache/dkcore-build; set it to "" to compile every time). The key is a hash of the preprocessed source, the command
and the compiler's version, so an edit to any header, flag or compiler compiles again. Entries unused for
CACHE_DAYS are deleted."""
import contextlib
import hashlib
import os
import platform
import shutil
import subprocess
import tempfile
import time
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
def _lock(path):
    """One process compiles a key while the others wait for it (no-op without fcntl, on Windows)."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    with open(path, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _prune(root):
    old = time.time() - CACHE_DAYS * 86400
    for e in os.scandir(root):
        with contextlib.suppress(OSError):                    # another process may be deleting it too
            if e.stat().st_mtime < old:
                shutil.rmtree(e.path) if e.is_dir() else os.unlink(e.path)


def _cached(root, name, compile_to, key):
    os.makedirs(root, mode=0o700, exist_ok=True)
    entry = os.path.join(root, f"{name}-{key}")
    with _lock(entry + ".lock"):
        if not os.path.exists(os.path.join(entry, name)):
            _prune(root)
            tmp = tempfile.mkdtemp(prefix="tmp_", dir=root)
            try:
                compile_to(os.path.join(tmp, name))
                os.rename(tmp, entry)                         # whole or not at all, with the .dSYM of a -g build
            except BaseException:
                shutil.rmtree(tmp, ignore_errors=True)
                raise
        os.utime(entry)
    return os.path.join(entry, name)


def build(flags=("-O2",), defines=(), name="test_core"):
    """Compile cpp/<name>.cpp with flags (cached per name, flags, defines); returns the executable's path."""
    memo = (name, tuple(flags), tuple(defines))
    if memo not in _BUILT:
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
        if root:
            _BUILT[memo] = _cached(root, name, compile_to, _key(cxx, compile_flags, src, link))
        else:
            _BUILT[memo] = os.path.join(tempfile.mkdtemp(prefix="dkcore_"), name)
            compile_to(_BUILT[memo])
    return _BUILT[memo]
