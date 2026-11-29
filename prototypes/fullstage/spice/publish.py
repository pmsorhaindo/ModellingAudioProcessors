"""Publication of ngspice reference runs, shared by spice/run_refs.py (12AX7) and spice6as6/run_refs.py (6AS6) (#130,
from PR #128's 6AS6 publisher).

Layout of an output directory <o> (out/, out_tight/; git-ignored), per case c (a model, or model_mode_bias):
  <o>/_staging_<c>_<rid>/   a run in progress: ngspice writes its traces here and the run's generator record
                            (GENERATOR) is saved beside them. Its writer holds an exclusive flock on RUN_LOCK inside it
                            for its whole life, so --clean can tell a live run from one whose writer was killed.
  <o>/<c>_run_<rid>/        a published run: renamed from its staging directory once its traces have been analysed in
                            place (a missing or unreadable trace fails the run before anything is published), then never
                            written again (only its RUN_LOCK file may be created by a reader).
  <o>/<c>.current           the pointer: the name of the current published run, replaced atomically (os.replace).
  <o>/<c>.lock              the per-case lock: publish() holds it exclusively over rename / pointer / prune (two
                            publishers cannot interleave, PR #128 review); a reader holds it shared only while it
                            resolves the pointer and pins the run.
  <o>/<c>_<analysis>_log.txt  ngspice's log of the last call of each analysis (kept after a failure, so not staged).

Readers (#130, 1): pinned(o, c) resolves the pointer and takes a shared flock on the run's RUN_LOCK, both under the
case lock, and holds the pin for the whole read. publish() keeps the current and the superseded run (for readers that
resolved the pointer without pinning, run_dir()) and deletes older ones, but never one that is pinned: it tries a
non-blocking exclusive flock on the run's RUN_LOCK and skips the run if that fails. A pinned read therefore completes on
its own run however many publications happen meanwhile, and publications never wait for a read (only for the pin
itself, a few system calls). A skipped run is deleted by the next publish or --clean once it is unpinned.

Durability (#130, 2): every trace is fsynced before its run is published; the pointer and every final JSON
(write_json: the reference_*.json files, the generator records) are written to a temporary file in the same directory,
fsynced, os.replace()d over the target and the directory fsynced. A writer killed at any point leaves the previous file
whole; at worst a *.tmp file is left, which clean() removes.

Housekeeping (#130, 3): clean(o, owns) removes staging directories whose writer is gone, superseded and orphaned run
directories that are not pinned, flat-layout traces left in <o>/ by the pre-#128 (6AS6) / pre-#130 (12AX7) layouts,
per-case .lock files of cases with nothing published, stale *.tmp files (the pointer's in <o>, a killed reference
write's in the script's directory), and stale _gen_*.cir netlists of <o>'s runs whose writer is gone. It deletes only
names of those forms whose case is one of the caller's (owns), and never a case's current run, its pointer, a pinned
run, a live staging directory or netlist, or a log (PR #165 review).
Reference writes (PR #165 review): write_reference() writes a case's canonical JSON only while the run it came from is
still the case's current run, under the case lock, so neither a pinned reader of a superseded run nor a writer that
lost a race to a newer run can replace a newer reference.

Lock portability (#130, 4): the locks are fcntl.flock, which is POSIX only. It works on macOS and Linux local
filesystems (this repo's machines and CI). On Linux NFS, flock is emulated with byte-range locks and works between
clients; on other network filesystems (SMB, some FUSE mounts) it may be advisory to one host only. There is no Windows
path: the module imports there (the netlist code that uses it still runs), but staging, publishing, pinning or
cleaning raises OSError. Keep out/ on a local disk.
Lock files are deleted only by clean(), while it holds them exclusively; every locker checks after locking that the path
still names the file it locked and retries otherwise, so a deleted lock file cannot split one lock into two.
"""
import json
import os
import re
import shutil
import time
import uuid
import warnings
from contextlib import contextmanager
try:
    import fcntl
except ImportError:          # pragma: no cover -- Windows: importable (netlists), but nothing can be published
    fcntl = None

GENERATOR = "generator.json"          # the run's generator record, inside its run directory
RUN_LOCK = ".lock"                    # inside each staging / run directory: writer (exclusive) and reader pins (shared)
STAGING = "_staging_"
# A run id: time, pid and a random suffix, all lower case (ngspice lower-cases `set` strings, which name the sine
# traces of an unsplit 'main' run; spice6as6/run_refs.case() is lower case for the same reason).
# clean() recognises PR #128's ids too (upper-case T).
RID = r"\d{8}[tT]\d{6}_\d+_[0-9a-f]{8}"
# clean(): anything unlocked must also be at least this old (s) to count as stale, which covers a writer between
# creating a staging directory or netlist and locking it, and a *.tmp file between creation and its os.replace.
GRACE_S = 60.0
# What clean() may delete, by name; <c> must also be one of the caller's cases (its `owns`), so nothing else in the
# directory matches (PR #165 review). In <o>: staging and run directories, the pointer's temporary file, the case lock,
# and the traces of the flat layouts (written straight into <o>/ before staging): <c>_op.txt, <c>_ac.txt,
# <c>_ac_<f>.txt, <c>_sine_<A>.txt, <c>_burst.txt, <c>_burst_<A>v.txt (logs, <c>_<analysis>_log.txt, are not traces).
STAGING_DIR = re.compile(rf"^{STAGING}(?P<c>.+)_(?P<rid>{RID})$")
RUN_DIR = re.compile(rf"^(?P<c>.+)_run_(?P<rid>{RID})$")
POINTER_TMP = re.compile(r"^(?P<c>.+)\.current\.[0-9a-f]{8}\.tmp$")
CASE_LOCK = re.compile(r"^(?P<c>.+)\.lock$")
TRACE = re.compile(r"op|ac|ac_[0-9.e+-]+|sine_[0-9.]+|burst|burst_[0-9.]+v")
# In the script's directory: write_json's temporary file of a reference / convergence JSON, and generated netlists
JSON_TMP = re.compile(r"^(reference|convergence)_[^/]+\.json\.[0-9a-f]{8}\.tmp$")
NETLIST = re.compile(r"^_gen_.+\.cir$")


class Superseded(UserWarning):
    """A reference JSON was not written: its run stopped being the case's current run before the write."""


def new_run_id():
    return f"{time.strftime('%Y%m%dt%H%M%S')}_{os.getpid()}_{uuid.uuid4().hex[:8]}"


def _fsync_dir(d):
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_text(path, text):
    """Replace `path` by `text` atomically and durably: temporary file in the same directory, fsync, os.replace, fsync
    of the directory. A writer killed at any point leaves `path` as it was (and perhaps a <path>.<id>.tmp)."""
    tmp = f"{path}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass
        raise
    _fsync_dir(os.path.dirname(os.path.abspath(path)))


def write_json(path, obj, indent=1):
    """json.dump(obj, open(path, "w"), indent=indent), the same bytes, written as write_text does."""
    write_text(path, json.dumps(obj, indent=indent))


def write_reference(o, c, run, path, obj):
    """Write the canonical JSON `path` of case c (write_json) from published run directory `run`, only if `run` is still
    c's current run, checked and written under the exclusive case lock so no publication interleaves (PR #165
    review): a reader pinned to a superseded run, or a writer whose run was superseded before it wrote, cannot replace
    a newer run's reference. Otherwise warns (Superseded) and writes nothing. True if written."""
    name = os.path.basename(run)
    with case_lock(o, c):
        cur = current(o, c)
        if cur == name:
            write_json(path, obj)
            return True
    warnings.warn(f"{path} not written: run {name} of {c} was superseded by {cur} before the write", Superseded,
                  stacklevel=2)
    return False


@contextmanager
def netlist(path, text):
    """Write the generated netlist `path` and hold an exclusive flock on it for the block (while ngspice reads it), then
    remove it: clean() deletes a netlist only if no writer holds it (PR #165 review), whatever output directory the
    writer uses."""
    _posix()
    with open(path, "w") as f:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            f.write(text)
            f.flush()
            yield path
        finally:
            try:
                os.remove(path)                # while still locked, so clean() never sees it unlocked and fresh
            except FileNotFoundError:
                pass


def _posix():
    if fcntl is None:        # pragma: no cover -- Windows
        raise OSError("spice/publish.py locks with fcntl.flock, which is POSIX only (macOS, Linux); see its docstring")


def _flock(fd, op):
    """flock that returns False instead of raising when a LOCK_NB lock is held elsewhere."""
    try:
        fcntl.flock(fd, op)
        return True
    except BlockingIOError:
        return False


@contextmanager
def case_lock(o, c, op=None):
    """Hold the per-case lock <o>/<c>.lock (op: LOCK_EX, the default, or LOCK_SH; | LOCK_NB to raise BlockingIOError
    if it is busy).
    Retries if the file was unlinked (clean()) or replaced while it waited: the lock is on the file the path names."""
    _posix()
    op = fcntl.LOCK_EX if op is None else op
    path = os.path.join(o, f"{c}.lock")
    while True:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, op)
            st = os.fstat(fd)
            try:
                now = os.stat(path)
            except FileNotFoundError:
                now = None
        except BaseException:
            os.close(fd)
            raise
        if now is not None and (now.st_dev, now.st_ino) == (st.st_dev, st.st_ino):
            break
        os.close(fd)
    try:
        yield fd
    finally:
        os.close(fd)


def current(o, c):
    """The name of case c's current published run in <o>, or None."""
    try:
        with open(os.path.join(o, f"{c}.current")) as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


def _try_remove_run(d):
    """Delete run (or staging) directory d unless its RUN_LOCK is held (pinned by a reader, or its writer alive).
    True if d is gone."""
    try:
        fd = os.open(os.path.join(d, RUN_LOCK), os.O_RDONLY)
    except FileNotFoundError:
        shutil.rmtree(d, ignore_errors=True)
        return not os.path.exists(d)
    try:
        if not _flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB):
            return False
        shutil.rmtree(d, ignore_errors=True)
        return not os.path.exists(d)
    finally:
        os.close(fd)


def _fsync_tree(d):
    for root, _, files in os.walk(d):
        for f in files:
            if f == RUN_LOCK:
                continue
            fd = os.open(os.path.join(root, f), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        _fsync_dir(root)


def _run_dir_of(o, n, c):
    """True if <o>/<n> is a run directory this publisher made for case c: named <c>_run_<rid> with a real run id (RID,
    nothing after it) and holding its GENERATOR record. publish()'s pruning and clean() delete nothing else, so a
    look-alike such as a backup <c>_run_<rid>_old/ is never touched (PR #165 review, round 2)."""
    m = RUN_DIR.match(n)
    return (m is not None and m["c"] == c and os.path.isdir(os.path.join(o, n))
            and os.path.isfile(os.path.join(o, n, GENERATOR)))


def publish(sdir, o, c, rid):
    """Publish a complete, analysed staged run of case c: fsync its files, rename it to <o>/<c>_run_<rid> (atomic, one
    filesystem), replace the pointer <o>/<c>.current atomically, then delete the run directories of c (_run_dir_of)
    older than the one just superseded, except pinned ones. The three steps hold the exclusive per-case lock, so two
    publishers of one case cannot interleave: pruning never removes a directory another publisher is about to point at
    (PR #128 review). `rid` must be a run id (new_run_id()). Returns the published directory."""
    _posix()
    if not re.fullmatch(RID, rid):
        raise ValueError(f"run id {rid!r} is not of the form new_run_id() makes")
    _fsync_tree(sdir)
    with case_lock(o, c):
        name = f"{c}_run_{rid}"
        new = os.path.join(o, name)
        os.rename(sdir, new)
        prev = current(o, c)
        write_text(os.path.join(o, f"{c}.current"), name + "\n")
        keep = {name, prev}
        for d in sorted(os.listdir(o)):
            if d not in keep and _run_dir_of(o, d, c):
                _try_remove_run(os.path.join(o, d))
    return new


def run_dir(o, c):
    """Case c's current published run directory (absolute, as <o>), resolved without pinning; None if none. A read of
    it survives one later publication (the superseded run is kept), not two: use pinned() for a whole read."""
    name = current(o, c)
    return None if name is None else os.path.join(o, name)


@contextmanager
def pinned(o, c):
    """Resolve case c's current published run and pin it for the block: yields its directory (absolute, as <o>); no
    publish() or clean() deletes it until the block exits (#130). FileNotFoundError if nothing is published."""
    _posix()
    with case_lock(o, c, fcntl.LOCK_SH):       # no publisher between reading the pointer and pinning the run
        name = current(o, c)
        if name is None:
            raise FileNotFoundError(f"no published run of {c} in {o}/ (no .current pointer)")
        d = os.path.join(o, name)
        fd = os.open(os.path.join(d, RUN_LOCK), os.O_RDONLY | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
        except BaseException:
            os.close(fd)
            raise
    try:
        yield d
    finally:
        os.close(fd)


class Staging:
    """A run in progress of case c in <o>: `with Staging(o, c) as st:` creates <o>/_staging_<c>_<rid>/ (st.path) with
    its writer lock held; st.publish() publishes it (publish()); leaving the block releases the lock and deletes the
    directory if it was not published, so a failed run leaves the pointer and every published run untouched."""

    def __init__(self, o, c, rid=None):
        self.o, self.c, self.rid = o, c, rid or new_run_id()
        self.name = f"{STAGING}{c}_{self.rid}"
        self.path = os.path.join(o, self.name)
        self.published = None
        self._fd = None

    def __enter__(self):
        _posix()
        os.makedirs(self.path)
        self._fd = os.open(os.path.join(self.path, RUN_LOCK), os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(self._fd, fcntl.LOCK_EX)
        return self

    def publish(self):
        self.published = publish(self.path, self.o, self.c, self.rid)
        return self.published

    def __exit__(self, *exc):
        try:
            if self.published is None:
                shutil.rmtree(self.path, ignore_errors=True)
        finally:
            os.close(self._fd)
        return False


def _old(path, now, grace_s):
    try:
        return now - os.lstat(path).st_mtime >= grace_s
    except FileNotFoundError:
        return False


def _unlocked(path, op=None):
    """True if nobody holds a flock on `path` (tested with a non-blocking lock, released at once); None if missing."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return None
    try:
        return _flock(fd, (fcntl.LOCK_SH if op is None else op) | fcntl.LOCK_NB)
    finally:
        os.close(fd)


def _staging_stale(d, now, grace_s):
    """A staging directory is stale when no writer holds its RUN_LOCK and it is older than grace_s (PR #128's staging
    directories have no RUN_LOCK: stale once old)."""
    return _old(d, now, grace_s) and _unlocked(os.path.join(d, RUN_LOCK)) is not False


def _flat_trace_case(n, owns):
    """The case c if `n` is a flat-layout trace <c>_<trace>.txt of one of the caller's cases, else None."""
    if not n.endswith(".txt"):
        return None
    stem = n[:-4]
    for i, ch in enumerate(stem):
        if ch == "_" and owns(stem[:i]) and TRACE.fullmatch(stem[i + 1:]):
            return stem[:i]
    return None


def _netlist_owner(p):
    """The output directory (realpath) a generated netlist writes into: the directory of its first literal wrdata
    target (pre-#130 flat layout), or that directory's parent if the target is in a staging directory. None if `p` is
    not a GENERATED netlist with a wrdata line."""
    try:
        with open(p) as f:
            text = f.read(1 << 20)
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("* GENERATED by "):
        return None
    for ln in text.splitlines():
        tok = ln.split()
        if tok[:1] == ["wrdata"] and len(tok) > 1 and "$" not in tok[1]:
            d = os.path.dirname(os.path.realpath(os.path.join(os.path.dirname(p), tok[1])))
            return os.path.dirname(d) if os.path.basename(d).startswith(STAGING) else d
    return None


def output_dir(script_dir, out):
    """<script_dir>/<out> if it is a directory strictly inside script_dir (relative or absolute `out`), else ValueError:
    the CLIs' --clean only cleans a script's own output directories (PR #165 review)."""
    o, top = os.path.realpath(os.path.join(script_dir, out)), os.path.realpath(script_dir)
    if o == top or os.path.commonpath([o, top]) != top:
        raise ValueError(f"--clean only cleans output directories inside {script_dir}, not {out!r}")
    return os.path.join(script_dir, out)


def clean(o, owns, netlists=None, grace_s=GRACE_S):
    """Remove the leftovers of killed or superseded runs from output directory <o>; returns the removed paths (sorted).
    Only the publisher's own files are touched: names of the forms above (STAGING_DIR, RUN_DIR, POINTER_TMP, CASE_LOCK,
    flat traces) whose case c satisfies owns(c), the caller's set of cases (PR #165 review). In <o>:
      - staging directories with no live writer (RUN_LOCK not held) older than grace_s;
      - per case, run directories (holding a GENERATOR record) other than the current one that are not pinned (the
        superseded one too: a reader that needs a run across publications pins it), and orphan ones (no pointer);
      - flat-layout traces; pointer temporary files older than grace_s;
      - the lock file of a case with no pointer and no run directory left, unlinked while held.
    In the script's directory `netlists` (if given): write_json temporary files of reference / convergence JSONs older
    than grace_s, and GENERATED _gen_*.cir netlists that write into <o> (read from the netlist: other output
    directories' are not touched), older than grace_s and not held by a writer (netlist()).
    Kept: every pointer, current run, pinned run, live staging directory and netlist, log, and anything not named as
    above or not of the caller's cases."""
    _posix()
    removed = []
    if not os.path.isdir(o):
        return removed
    now = time.time()
    names = sorted(os.listdir(o))
    cases = set()
    for n in names:
        p = os.path.join(o, n)
        m = STAGING_DIR.match(n) or POINTER_TMP.match(n)
        if m and owns(m["c"]):
            if os.path.isdir(p) and n.startswith(STAGING) and _staging_stale(p, now, grace_s):
                shutil.rmtree(p, ignore_errors=True)
                removed.append(p)
            elif os.path.isfile(p) and n.endswith(".tmp") and _old(p, now, grace_s):
                os.remove(p)
                removed.append(p)
            continue
        if os.path.isfile(p) and _flat_trace_case(n, owns):
            os.remove(p)
            removed.append(p)
            continue
        for rx in (RUN_DIR, CASE_LOCK):
            m = rx.match(n)
            if m and owns(m["c"]):
                cases.add(m["c"])
        if n.endswith(".current") and owns(n[:-len(".current")]):
            cases.add(n[:-len(".current")])
    for c in sorted(cases):
        with case_lock(o, c):
            cur = current(o, c)
            left = False
            for n in sorted(os.listdir(o)):
                d = os.path.join(o, n)
                m = RUN_DIR.match(n)
                if not m or m["c"] != c or n == cur or not os.path.isdir(d):
                    continue
                if _run_dir_of(o, n, c) and _try_remove_run(d):
                    removed.append(d)
                else:
                    left = True          # pinned, or run-shaped but not ours (no record): keep it and the lock
            if cur is None and not left:      # nothing published or pinned: an orphan lock, unlinked while held
                p = os.path.join(o, f"{c}.lock")
                os.remove(p)
                removed.append(p)
    if netlists is not None:
        ro = os.path.realpath(o)
        for n in sorted(os.listdir(netlists)):
            p = os.path.join(netlists, n)
            if not (os.path.isfile(p) and _old(p, now, grace_s)):
                continue
            if JSON_TMP.match(n) or (NETLIST.match(n) and _netlist_owner(p) == ro
                                     and _unlocked(p, fcntl.LOCK_EX) is True):
                os.remove(p)
                removed.append(p)
    return sorted(removed)
