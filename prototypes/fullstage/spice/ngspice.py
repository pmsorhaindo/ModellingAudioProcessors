"""Which ngspice the reference runners use, and how they call it (#126). Shared by spice/run_refs.py (12AX7),
spice6as6/run_refs.py (6AS6) and dk6as6/grid.py.

Binary: $NGSPICE if set, else default_path():
  - Apple Silicon (macOS on arm64, also when this Python runs under Rosetta): the native arm64 ngspice 41 built from
    the official source tarball by spice/build_ngspice.sh into NATIVE_PREFIX (~/Developer/tools/ngspice-41-arm64).
    The conda-forge osx-64 build under Rosetta is never the default: two such processes finished their output and
    then hung, unkillable, for ~2 h (#126, found in #111).
  - anywhere else (Linux, Intel macOS): <prototypes/fullstage>/.ngenv/bin/ngspice, the conda-forge ngspice=41 env of
    spice/README.md, native on those machines.
An explicit $NGSPICE is resolved once, as a shell would: a bare name through $PATH, a relative path against the
current directory (PR #173 review), so the batch calls, the version check and the Rosetta check all use one absolute
file whatever directory each call runs in. On Apple Silicon an x86_64-only binary is refused if it is the default
(an x86 build installed in the native prefix) and warns (RosettaWarning) if it was given explicitly, so a Rosetta run
is never silent. A binary with an arm64 slice always runs it: from a Python under Rosetta, call() starts a universal
binary with `arch -arm64` (argv()), which would otherwise pick its x86_64 slice.

Calls: call() runs ngspice in its own process group with a wall-clock timeout (TIMEOUT_S, $NGSPICE_TIMEOUT_S, default
4 h): past it the group is killed (SIGKILL) and reaped with a bounded wait (KILL_WAIT_S), and TimeoutError is raised,
so nothing waits forever even on a child that does not die (#111, PR #121). An interruption of the caller (Ctrl-C's
KeyboardInterrupt, any exception while waiting) kills and reaps the group the same way before it propagates: the
child's own session does not get the terminal's SIGINT (PR #173 review).

Failures: failure() is the message of a call that returned non-zero: its exit status (or the signal that killed it) and
the tail of its log, so a CI failure says why ngspice (or a test's stand-in) failed even when the log file itself is
lost with the runner's tmp dir (#174).
"""
import ctypes
import os
import platform
import shutil
import signal
import struct
import subprocess
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # prototypes/fullstage
VERSION = "41"                       # the ngspice every committed reference was made with (generator "ngspice-41")
NATIVE_PREFIX = os.path.join("~", "Developer", "tools", f"ngspice-{VERSION}-arm64")
CONDA_ENV = os.path.join(ROOT, ".ngenv")
# The longest single call so far took 3 h 52 min (EHX-1 T 0.35 mA 8 V burst, under Rosetta, 15 runs sharing the CPU;
# dk6as6/RESULTS.md); measured native run times are in spice/README.md.
TIMEOUT_S = float(os.environ.get("NGSPICE_TIMEOUT_S", 4 * 3600))
KILL_WAIT_S = 30.0
LOG_TAIL_LINES = 20                  # failure(): the last lines of a failed call's log quoted in the error
LOG_TAIL_CHARS = 4000                # ... and at most this many characters of them

# Mach-O magics and CPU types (<mach-o/loader.h>, <mach-o/fat.h>, <mach/machine.h>)
_MH_MAGIC_64 = 0xfeedfacf
_FAT_MAGIC, _FAT_MAGIC_64 = 0xcafebabe, 0xcafebabf
_CPU = {0x01000007: "x86_64", 0x0100000c: "arm64"}


class RosettaWarning(UserWarning):
    """The ngspice in use is an x86_64-only binary on Apple Silicon, so it runs under Rosetta (#126)."""


def _hw_arm64():
    """The kernel's hw.optional.arm64 (1 on Apple Silicon, also for a process under Rosetta), read with
    sysctlbyname() from libSystem by absolute path: no $PATH lookup (PR #173 review: `sysctl` is in /usr/sbin, often
    not on PATH). Falls back to /usr/sbin/sysctl; False if neither answers."""
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        val, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
        if libc.sysctlbyname(b"hw.optional.arm64", ctypes.byref(val), ctypes.byref(size), None,
                             ctypes.c_size_t(0)) == 0:
            return val.value == 1
    except (OSError, AttributeError):
        pass
    try:
        r = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True,
                           timeout=10, env={})
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() == "1"


def apple_silicon(system=None, machine=None):
    """True on macOS on an arm64 Mac, also when this Python is itself an x86_64 process under Rosetta (then
    platform.machine() says x86_64 and hw.optional.arm64 says 1)."""
    system = platform.system() if system is None else system
    machine = platform.machine() if machine is None else machine
    if system != "Darwin":
        return False
    return machine == "arm64" or _hw_arm64()


def default_path(native=None):
    """The default ngspice binary: the native arm64 build on Apple Silicon (native=None: apple_silicon()), else the
    conda env's."""
    if apple_silicon() if native is None else native:
        return os.path.join(os.path.expanduser(NATIVE_PREFIX), "bin", "ngspice")
    return os.path.join(CONDA_ENV, "bin", "ngspice")


def resolve(name, env=None):
    """`name` as the absolute file a shell would run: a bare name (no '/') through env's PATH, a relative path against
    the current directory. A bare name not on PATH is returned unchanged, so importing a runner never fails (commands
    such as --analyse-only need no ngspice); call() refuses it (FileNotFoundError) before anything is started."""
    env = os.environ if env is None else env
    if os.sep not in name:
        found = shutil.which(name, path=env.get("PATH", os.defpath))
        # absolute even when found through an empty or relative PATH entry ("" or "." is the current directory,
        # which `cwd` may change: PR #173 review, round 2)
        return os.path.abspath(found) if found else name
    return os.path.abspath(name)


def path(env=None):
    """The ngspice binary the runners use: $NGSPICE if set (and not empty, resolve()d), else default_path()."""
    env = os.environ if env is None else env
    return resolve(env["NGSPICE"], env) if env.get("NGSPICE") else default_path()


def macho_archs(fn):
    """The CPU architectures of Mach-O executable `fn` ({'arm64'}, {'x86_64'}, both for a universal binary; an unknown
    CPU type is named by its number), or None if `fn` is not a 64-bit Mach-O file or a fat one (a script, an ELF
    binary) or cannot be read."""
    try:
        with open(fn, "rb") as f:
            head = f.read(8)
            if len(head) < 8:
                return None
            if struct.unpack("<I", head[:4])[0] == _MH_MAGIC_64:
                cpu = struct.unpack("<I", head[4:])[0]
                return {_CPU.get(cpu, hex(cpu))}
            magic, n = struct.unpack(">II", head)
            if magic not in (_FAT_MAGIC, _FAT_MAGIC_64) or not 0 < n < 64:
                return None                  # (0xcafebabe with a large count is a Java class file)
            size = 20 if magic == _FAT_MAGIC else 32
            archs = set()
            for _ in range(n):
                entry = f.read(size)
                if len(entry) < size:
                    return None
                cpu = struct.unpack(">I", entry[:4])[0]
                archs.add(_CPU.get(cpu, hex(cpu)))
            return archs
    except OSError:
        return None


def under_rosetta(fn, native=None):
    """True if executable `fn` would run under Rosetta: Apple Silicon (native=None: apple_silicon()) and a Mach-O
    binary with no arm64 slice. False for anything else, including scripts and unreadable files. (A universal binary
    is not: call() starts its arm64 slice explicitly, argv().)"""
    archs = macho_archs(fn)
    return bool(archs) and "arm64" not in archs and (apple_silicon() if native is None else native)


_checked = set()


def check(fn):
    """Refuse (RuntimeError) the default native path if it holds a binary that would run under Rosetta (an x86 build in
    NATIVE_PREFIX); warn (RosettaWarning), once per binary, for any other such binary (an explicit NGSPICE)."""
    if fn in _checked:
        return
    if under_rosetta(fn):
        if os.path.abspath(fn) == default_path(True):
            raise RuntimeError(f"{fn} is an x86_64-only ngspice in the native default prefix: it would run under "
                               f"Rosetta (#126). Rebuild it on this Mac with spice/build_ngspice.sh.")
        warnings.warn(f"{fn} is an x86_64-only ngspice and runs under Rosetta on this Apple Silicon Mac: such runs "
                      f"have hung unkillably for hours (#126). Build the native one with spice/build_ngspice.sh "
                      f"(default {default_path(True)}) and unset NGSPICE.", RosettaWarning, stacklevel=3)
    _checked.add(fn)


def argv(binary, native=None, machine=None):
    """The command line prefix that runs `binary`: [binary], or on Apple Silicon (native=None: apple_silicon()), when
    this Python is not itself arm64 (machine=None: platform.machine(), x86_64 under Rosetta), ["/usr/bin/arch",
    "-arm64", binary] for a Mach-O binary with an arm64 slice. A universal binary started from a translated process
    would otherwise run its x86_64 slice under Rosetta (PR #173 review, round 2); `arch` execs it in place, so the
    process group and its kill are unchanged."""
    machine = platform.machine() if machine is None else machine
    archs = macho_archs(binary)
    if machine != "arm64" and archs and "arm64" in archs and (apple_silicon() if native is None else native):
        return ["/usr/bin/arch", "-arm64", binary]
    return [binary]


def call(binary, args, cwd, timeout=None):
    """(returncode, stdout + stderr) of `binary args` run in `cwd`, with a wall-clock limit of `timeout` s (TIMEOUT_S
    if None): past it the process group is killed, reaped with a bounded wait, and TimeoutError raised; the same kill
    and reap if the wait is interrupted (KeyboardInterrupt), which then propagates. `binary` is resolve()d against the
    caller's directory and PATH, not `cwd`."""
    timeout = TIMEOUT_S if timeout is None else timeout
    binary = resolve(binary)        # one absolute file for the check and the run, whatever `cwd` is
    if not os.path.isabs(binary):   # a bare name not on PATH: Popen would search PATH again from `cwd`, where an empty
        raise FileNotFoundError(    # or "." entry could find another file (PR #173 review, round 3)
            f"ngspice {binary!r} is not on PATH ({os.environ.get('PATH', os.defpath)!r}); set NGSPICE to a path")
    check(binary)
    p = subprocess.Popen([*argv(binary), *args], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"ngspice {' '.join(args)} ran past {timeout:g} s: {_kill(p)}") from None
    except BaseException:          # KeyboardInterrupt (Ctrl-C reaches only our process group), SystemExit, ...
        _kill(p)
        raise
    return p.returncode, out + err


def _kill(p):
    """SIGKILL the process group of `p` (start_new_session: its pgid is its pid) and reap it with a bounded wait;
    returns what happened."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        p.communicate(timeout=KILL_WAIT_S)
        return "killed"
    except subprocess.TimeoutExpired:
        return f"killed but not reaped after {KILL_WAIT_S:g} s (pid {p.pid})"


def version(binary):
    """ngspice's version string, e.g. 'ngspice-41' (the generator records' "ngspice")."""
    _, txt = call(binary, ["--version"], cwd=None, timeout=60)
    return next((ln.strip("* ").split(":")[0].strip() for ln in txt.splitlines() if "ngspice-" in ln), txt.strip())


def status(code):
    """`code` (a returncode) in words: 'exit 1', or 'killed by SIGKILL' for a negative one (the child died of that
    signal)."""
    if code is not None and code < 0:
        try:
            return f"killed by {signal.Signals(-code).name}"
        except ValueError:
            return f"killed by signal {-code}"
    return f"exit {code}"


def failure(what, code, log, log_path):
    """The message of a failed call: 'ngspice failed on <what>: <status>, see <log_path>', then the last
    LOG_TAIL_LINES lines (at most LOG_TAIL_CHARS characters) of its log `log`, each prefixed '  | ' (#174)."""
    tail = (log or "").rstrip()[-LOG_TAIL_CHARS:].splitlines()[-LOG_TAIL_LINES:]
    body = "\n".join("  | " + ln for ln in tail) if tail else "  | (empty)"
    return f"ngspice failed on {what}: {status(code)}, see {log_path}; the end of its log:\n{body}"
