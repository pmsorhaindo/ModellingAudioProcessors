"""Which ngspice the reference runners use, and how they call it (#126). Shared by spice/run_refs.py (12AX7),
spice6as6/run_refs.py (6AS6) and dk6as6/grid.py.

Binary: $NGSPICE if set, else default_path():
  - Apple Silicon (macOS on arm64, also when this Python runs under Rosetta): the native arm64 ngspice 41 built from
    the official source tarball by spice/build_ngspice.sh into NATIVE_PREFIX (~/Developer/tools/ngspice-41-arm64).
    The conda-forge osx-64 build under Rosetta is never the default: two such processes finished their output and
    then hung, unkillable, for ~2 h (#126, found in #111).
  - anywhere else (Linux, Intel macOS): <prototypes/fullstage>/.ngenv/bin/ngspice, the conda-forge ngspice=41 env of
    spice/README.md, native on those machines.
An explicit $NGSPICE is used as given; on Apple Silicon an x86_64-only binary warns (RosettaWarning) when it is first
called, so a Rosetta run is never silent.

Calls: call() runs ngspice with a wall-clock timeout (TIMEOUT_S, $NGSPICE_TIMEOUT_S, default 4 h): past it the process
group is killed (SIGKILL) and reaped with a bounded wait (KILL_WAIT_S), and TimeoutError is raised, so nothing waits
forever even on a child that does not die (#111, PR #121).
"""
import os
import platform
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

# Mach-O magics and CPU types (<mach-o/loader.h>, <mach-o/fat.h>, <mach/machine.h>)
_MH_MAGIC_64 = 0xfeedfacf
_FAT_MAGIC, _FAT_MAGIC_64 = 0xcafebabe, 0xcafebabf
_CPU = {0x01000007: "x86_64", 0x0100000c: "arm64"}


class RosettaWarning(UserWarning):
    """The ngspice in use is an x86_64-only binary on Apple Silicon, so it runs under Rosetta (#126)."""


def apple_silicon(system=None, machine=None):
    """True on macOS on an arm64 Mac, also when this Python is itself an x86_64 process under Rosetta (then
    platform.machine() says x86_64 and the sysctl hw.optional.arm64 says 1)."""
    system = platform.system() if system is None else system
    machine = platform.machine() if machine is None else machine
    if system != "Darwin":
        return False
    if machine == "arm64":
        return True
    try:
        r = subprocess.run(["sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.stdout.strip() == "1"


def default_path(native=None):
    """The default ngspice binary: the native arm64 build on Apple Silicon (native=None: apple_silicon()), else the
    conda env's."""
    if apple_silicon() if native is None else native:
        return os.path.join(os.path.expanduser(NATIVE_PREFIX), "bin", "ngspice")
    return os.path.join(CONDA_ENV, "bin", "ngspice")


def path(env=None):
    """The ngspice binary the runners use: $NGSPICE if set (and not empty), else default_path()."""
    env = os.environ if env is None else env
    return env.get("NGSPICE") or default_path()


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
    binary with no arm64 slice. False for anything else, including scripts and unreadable files."""
    archs = macho_archs(fn)
    return bool(archs) and "arm64" not in archs and (apple_silicon() if native is None else native)


_checked = set()


def check(fn):
    """Warn (RosettaWarning) once per binary if `fn` would run under Rosetta."""
    if fn in _checked:
        return
    _checked.add(fn)
    if under_rosetta(fn):
        warnings.warn(f"{fn} is an x86_64-only ngspice and runs under Rosetta on this Apple Silicon Mac: such runs "
                      f"have hung unkillably for hours (#126). Build the native one with spice/build_ngspice.sh "
                      f"(default {default_path(True)}) and unset NGSPICE.", RosettaWarning, stacklevel=3)


def call(binary, args, cwd, timeout=None):
    """(returncode, stdout + stderr) of `binary args` run in `cwd`, with a wall-clock limit of `timeout` s (TIMEOUT_S
    if None): past it the process group is killed, reaped with a bounded wait, and TimeoutError raised."""
    timeout = TIMEOUT_S if timeout is None else timeout
    check(binary)
    p = subprocess.Popen([binary, *args], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            p.communicate(timeout=KILL_WAIT_S)
            reaped = "killed"
        except subprocess.TimeoutExpired:
            reaped = f"killed but not reaped after {KILL_WAIT_S:g} s (pid {p.pid})"
        raise TimeoutError(f"ngspice {' '.join(args)} ran past {timeout:g} s: {reaped}") from None
    return p.returncode, out + err


def version(binary):
    """ngspice's version string, e.g. 'ngspice-41' (the generator records' "ngspice")."""
    _, txt = call(binary, ["--version"], cwd=None, timeout=60)
    return next((ln.strip("* ").split(":")[0].strip() for ln in txt.splitlines() if "ngspice-" in ln), txt.strip())
