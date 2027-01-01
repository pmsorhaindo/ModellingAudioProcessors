"""Compile a cpp/*.cpp harness (test_core, bench) with the project's warning flags. Standard library only, so that
cpp/bench.py runs without numpy / scipy. Used by cpp/validate_cpp.py, cpp/bench.py and cpp/tests.

Executables are kept between runs, and shared by processes running at once, in $DKCORE_BUILD_CACHE/harnesses (default
~/.cache/dkcore-build; set it to "" to compile every time). The source is preprocessed once; the key is a hash of that
text, the command and the compiler's version, and that same text is what is compiled, so an edit to any header, flag
or compiler compiles again and an edit made during a compile cannot end up under the wrong key. Entries unused for
CACHE_DAYS are deleted. The cache writes and deletes only inside harnesses/, a directory it made and tagged
(CACHEDIR.TAG); if harnesses/ exists without that tag, every build compiles afresh. There is no cache on Windows (no
fcntl)."""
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


_BUILT = {}                                                   # (name, flags, defines) -> (executable, cached)
CACHE_DAYS = 14
_STORE = "harnesses"
_TAG = ("Signature: 8a477f597d28d172789f06886806bc55\n"
        "# Compiled test harnesses of prototypes/fullstage/cpp/build.py. See https://bford.info/cachedir/\n")
_ENTRY = re.compile(r"(?P<name>[A-Za-z0-9_]+)-[0-9a-f]{32}")      # how _cached() names an entry
_TMP = "dkcore-tmp-"


def cache_dir():
    d = os.environ.get("DKCORE_BUILD_CACHE")
    return os.path.join(os.path.expanduser("~"), ".cache", "dkcore-build") if d is None else d


def _run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def _key(source, cxx, compile_flags, link):
    """Everything the executable depends on: the preprocessed source, the flags and the compiler."""
    h = hashlib.sha256()
    for part in (source, _run([cxx, "--version"]), repr([cxx, *compile_flags, *link]), platform.platform()):
        h.update(part.encode() + b"\0")
    return h.hexdigest()[:32]


def _store(root, name=_STORE, tag_text=_TAG):
    """root/<name> (harnesses/) if this cache made it, else None. Made here with its tag, or waited for if another
    process is making it; a directory of that name without the tag is someone else's and is left alone. dk/kernel.py
    keeps its library in a store of its own, with its own name and tag."""
    store = os.path.join(root, name)
    tag = os.path.join(store, "CACHEDIR.TAG")
    os.makedirs(root, mode=0o700, exist_ok=True)
    try:
        os.mkdir(store, 0o700)
    except FileExistsError:
        for _ in range(40):                                   # the process that made it writes the tag next
            with contextlib.suppress(OSError), open(tag) as f:
                return store if f.read() == tag_text and not os.path.islink(store) else None
            time.sleep(0.05)
        return None
    with open(tag + ".new", "w") as f:
        f.write(tag_text)
    os.rename(tag + ".new", tag)                              # readers see the whole tag or none
    return store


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


def _prune(store, keep):
    """Delete the entries (and their locks) unused for CACHE_DAYS, and leftovers of killed compiles. Each entry is
    removed under its lock and only if still unused, so a process that is reusing it keeps it."""
    old = time.time() - CACHE_DAYS * 86400
    for e in os.scandir(store):
        if e.name.startswith(_TMP):
            if e.is_dir(follow_symlinks=False) and _stale(e.path, old):
                shutil.rmtree(e.path, ignore_errors=True)
            continue
        is_lock = e.name.endswith(".lock")
        m = _ENTRY.fullmatch(e.name.removesuffix(".lock"))
        if not m or not _stale(e.path, old):
            continue
        entry = os.path.join(store, m.group(0))
        if entry == keep or (os.path.lexists(entry) if is_lock else not (
                e.is_dir(follow_symlinks=False) and os.path.isfile(os.path.join(entry, m.group("name"))))):
            continue                                          # a lock goes with its entry; not an entry
        with _lock(entry + ".lock", wait=False) as mine:
            if not mine or (os.path.lexists(entry) if is_lock else not _stale(entry, old)):
                continue                                      # in use, or used since the scan
            shutil.rmtree(entry, ignore_errors=True)
            if not os.path.lexists(entry):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(entry + ".lock")


def _reuse(exe):
    """Mark exe's entry used, under its lock, so _prune() keeps it; False if it has been pruned, or the whole store
    removed (then build() makes it again). Nothing is created unless the executable is there."""
    entry = os.path.dirname(exe)
    if not os.path.isfile(exe):
        return False
    try:
        with _lock(entry + ".lock"):
            if not os.path.isfile(exe):
                return False
            os.utime(entry)
            return True
    except FileNotFoundError:                                 # the store went between the check and the lock
        return False


def _cached(store, name, key, compile_to):
    """The executable for key, compiled into store unless it is there already."""
    entry = os.path.join(store, f"{name}-{key}")
    exe = os.path.join(entry, name)
    with _lock(entry + ".lock"):
        if not os.path.isfile(exe):
            _prune(store, keep=entry)
            tmp = tempfile.mkdtemp(prefix=_TMP, dir=store)
            try:
                compile_to(os.path.join(tmp, name))
                shutil.rmtree(entry, ignore_errors=True)      # an entry without its executable, if any
                os.rename(tmp, entry)                         # whole or not at all, with the .dSYM of a -g build
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        os.utime(entry)                                       # in use: _prune() keeps it
    return exe


def build(flags=("-O2",), defines=(), name="test_core"):
    """Compile cpp/<name>.cpp with flags (cached per name, flags, defines); returns the executable's path."""
    memo = (name, tuple(flags), tuple(defines))
    if memo in _BUILT:
        exe, cached = _BUILT[memo]
        if _reuse(exe) if cached else os.path.isfile(exe):
            return exe
    cxx = compiler()
    if cxx is None:
        raise FileNotFoundError("no C++ compiler (set CXX)")
    link = (["-static-libstdc++", "-static-libgcc"]
            if platform.system() == "Linux" and "-fsanitize=thread" not in flags else [])
    compile_flags = [*CXXFLAGS, *flags, *(f"-D{d}" for d in defines)]
    source = _run([cxx, *compile_flags, "-E", os.path.join(HERE, name + ".cpp")])

    def compile_to(exe):                                      # the text that was hashed, not the files again
        with open(exe + ".ii", "w") as f:
            f.write(source)
        try:                                                  # (clang -pedantic warns at each line marker in it)
            _run([cxx, *compile_flags, "-Wno-gnu-line-marker", "-o", exe, exe + ".ii", *link])
        finally:
            os.unlink(exe + ".ii")
    root = cache_dir()
    store = _store(root) if root and fcntl else None
    if store:
        exe = _cached(store, name, _key(source, cxx, compile_flags, link), compile_to)
    else:
        exe = os.path.join(tempfile.mkdtemp(prefix="dkcore_"), name)
        compile_to(exe)
    _BUILT[memo] = (exe, bool(store))
    return exe
