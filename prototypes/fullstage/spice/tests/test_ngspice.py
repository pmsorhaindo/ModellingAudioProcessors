"""spice/ngspice.py (#126): which ngspice the reference runners use by default, the Rosetta check and the wall-clock
limit of the 12AX7 runner's calls. No ngspice needed: stand-in executables and synthetic Mach-O headers."""
import os
import signal
import struct
import subprocess
import sys
import time
import warnings
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))
from spice import ngspice as N  # noqa: E402 -- after the sys.path setup
from spice import run_refs as R  # noqa: E402 -- after the sys.path setup

X86, ARM = 0x01000007, 0x0100000c


def thin(tmp_path, cpu, name="ngspice"):
    p = tmp_path / name
    p.write_bytes(struct.pack("<II", 0xfeedfacf, cpu) + bytes(24))
    return str(p)


def fat(tmp_path, cpus, magic=0xcafebabe, name="ngspice"):
    size = 20 if magic == 0xcafebabe else 32
    p = tmp_path / name
    p.write_bytes(struct.pack(">II", magic, len(cpus))
                  + b"".join(struct.pack(">I", c) + bytes(size - 4) for c in cpus))
    return str(p)


def test_default_is_native_on_apple_silicon():
    """Apple Silicon: the native build's prefix (spice/build_ngspice.sh's default), never the conda env, whose osx-64
    ngspice runs under Rosetta; elsewhere the conda env's ngspice (native on Linux and Intel macs)."""
    native = N.default_path(native=True)
    assert native == os.path.join(os.path.expanduser("~/Developer/tools/ngspice-41-arm64"), "bin", "ngspice")
    assert not native.startswith(N.CONDA_ENV)
    assert N.default_path(native=False) == os.path.join(N.CONDA_ENV, "bin", "ngspice")


def test_build_script_installs_into_the_default_prefix():
    """build_ngspice.sh's default prefix, version and tarball are the ones ngspice.py looks for (#126)."""
    sh = open(os.path.join(os.path.dirname(HERE), "build_ngspice.sh")).read()
    assert 'PREFIX="${1:-$HOME/Developer/tools/ngspice-${VERSION}-arm64}"' in sh
    assert f"VERSION={N.VERSION}\n" in sh
    assert N.NATIVE_PREFIX == os.path.join("~", "Developer", "tools", f"ngspice-{N.VERSION}-arm64")


def test_apple_silicon_detection():
    assert N.apple_silicon("Darwin", "arm64")
    assert not N.apple_silicon("Linux", "aarch64")
    assert not N.apple_silicon("Linux", "x86_64")
    if sys.platform == "darwin":     # an x86_64 Python (under Rosetta or on an Intel mac): asks the kernel
        assert N.apple_silicon("Darwin", "x86_64") == N.apple_silicon()


def test_explicit_ngspice_wins():
    assert N.path({"NGSPICE": "/opt/x/ngspice"}) == "/opt/x/ngspice"
    assert N.path({"NGSPICE": ""}) == N.default_path()
    assert N.path({}) == N.default_path()


def test_macho_archs(tmp_path):
    assert N.macho_archs(thin(tmp_path, X86)) == {"x86_64"}
    assert N.macho_archs(thin(tmp_path, ARM)) == {"arm64"}
    assert N.macho_archs(fat(tmp_path, [X86, ARM])) == {"x86_64", "arm64"}
    assert N.macho_archs(fat(tmp_path, [X86], magic=0xcafebabf)) == {"x86_64"}
    script = tmp_path / "script"
    script.write_text("#!/bin/sh\nexit 0\n")
    assert N.macho_archs(str(script)) is None
    elf = tmp_path / "elf"
    elf.write_bytes(b"\x7fELF" + bytes(60))
    assert N.macho_archs(str(elf)) is None
    java = tmp_path / "Java.class"                  # also starts 0xcafebabe, then a version, not an arch count
    java.write_bytes(struct.pack(">II", 0xcafebabe, 0x00000041) + bytes(32))
    assert N.macho_archs(str(java)) is None
    assert N.macho_archs(str(tmp_path / "missing")) is None


def test_under_rosetta(tmp_path):
    """Only an x86_64-only Mach-O on Apple Silicon runs under Rosetta; a universal binary runs its arm64 slice."""
    assert N.under_rosetta(thin(tmp_path, X86), native=True)
    assert not N.under_rosetta(thin(tmp_path, X86), native=False)
    assert not N.under_rosetta(thin(tmp_path, ARM), native=True)
    assert not N.under_rosetta(fat(tmp_path, [X86, ARM]), native=True)
    script = tmp_path / "script"
    script.write_text("#!/bin/sh\n")
    assert not N.under_rosetta(str(script), native=True)


def test_rosetta_ngspice_warns_once(tmp_path, monkeypatch):
    """An explicit x86_64 NGSPICE on Apple Silicon is allowed but warns, once per binary, before it is run."""
    monkeypatch.setattr(N, "apple_silicon", lambda *a: True)
    monkeypatch.setattr(N, "_checked", set())
    x86 = thin(tmp_path, X86)
    with pytest.warns(N.RosettaWarning, match="under Rosetta"):
        N.check(x86)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        N.check(x86)                                  # once only
        N.check(thin(tmp_path, ARM, name="native"))   # a native binary never warns


def test_installed_default_is_native():
    """On this machine: if the default ngspice is installed, it does not run under Rosetta."""
    p = N.default_path()
    if not os.path.exists(p):
        pytest.skip(f"no ngspice at {p}")
    assert not N.under_rosetta(p)


def test_12ax7_calls_have_a_wall_clock_limit(tmp_path, monkeypatch):
    """The 12AX7 runner's ngspice calls are killed at NGSPICE_TIMEOUT_S like the 6AS6 runner's (#126: before, a hung
    ngspice blocked spice/run_refs.py forever), nothing left running and the generated netlist removed."""
    pidfile = tmp_path / "pid"
    fake = tmp_path / "ngspice"
    fake.write_text('#!/bin/sh\necho $$ > "$PIDFILE"\nexec sleep 600\n')
    fake.chmod(0o755)
    monkeypatch.setattr(R, "NGSPICE", str(fake))
    monkeypatch.setattr(R, "NGSPICE_TIMEOUT_S", 1.0)
    monkeypatch.setenv("PIDFILE", str(pidfile))
    t0 = time.monotonic()
    with pytest.raises(TimeoutError, match="ran past 1 s: killed"):
        R.run("dz", out=str(tmp_path / "out"), write=False)
    assert time.monotonic() - t0 < 30
    with pytest.raises(ProcessLookupError):
        os.kill(int(pidfile.read_text()), 0)
    assert not [f for f in os.listdir(R.HERE) if f.startswith("_gen_") and tmp_path.name in f]



def test_failure_message():
    """#174: a failed call's message names the exit status or the killing signal, and quotes the end of its log."""
    assert N.status(1) == "exit 1" and N.status(-signal.SIGKILL) == "killed by SIGKILL"
    assert N.status(-200) == "killed by signal 200"
    log = "".join(f"l{i}\n" for i in range(50))
    msg = N.failure("burst (dz)", 1, log, "out/dz_burst_log.txt")
    assert msg.startswith("ngspice failed on burst (dz): exit 1, see out/dz_burst_log.txt; the end of its log:\n")
    assert msg.split("\n")[1:] == [f"  | l{i}" for i in range(30, 50)]
    assert N.failure("main (dz)", -9, "", "x").endswith("killed by SIGKILL, see x; the end of its log:\n  | (empty)")
    assert len(N.failure("x", 1, "y" * 10**6, "x")) < N.LOG_TAIL_CHARS + 200      # one huge line is capped


def test_12ax7_failed_call_reports_its_status_and_log_tail(tmp_path, monkeypatch):
    """#174, for the 12AX7 runner: its RuntimeError carries the exit status and the end of the log."""
    fake = tmp_path / "ngspice"
    fake.write_text('#!/bin/sh\necho "first"\necho "stand-in error" >&2\nexit 2\n')
    fake.chmod(0o755)
    monkeypatch.setattr(R, "NGSPICE", str(fake))
    with pytest.raises(RuntimeError, match="ngspice failed on main") as e:
        R.run("dz", out=str(tmp_path / "out"), write=False)
    assert ": exit 2, see " in str(e.value) and str(e.value).endswith("\n  | first\n  | stand-in error")

# PR #173 review: detection without PATH, one resolved executable for every use, cleanup on interruption.

ROOT = os.path.dirname(os.path.dirname(HERE))
STANDIN = '#!/bin/sh\nif [ "$1" = --version ]; then echo "** ngspice-41 : stand-in"; fi\nexit 0\n'


def _translated_python():
    """A command running the system Python as x86_64 under Rosetta, or None if this machine cannot."""
    if sys.platform != "darwin" or not N._hw_arm64() or not os.path.exists("/usr/bin/python3"):
        return None
    cmd = ["/usr/bin/arch", "-x86_64", "/usr/bin/python3"]
    try:
        r = subprocess.run(cmd + ["-c", "import platform; print(platform.machine())"], capture_output=True, text=True,
                           timeout=60, env={"PATH": "/usr/bin:/bin"})
    except (OSError, subprocess.SubprocessError):
        return None
    return cmd if r.returncode == 0 and r.stdout.strip() == "x86_64" else None


def test_hw_arm64_needs_no_path(monkeypatch):
    """hw.optional.arm64 is read without $PATH (sysctl lives in /usr/sbin, often not on it)."""
    monkeypatch.setenv("PATH", "")
    if sys.platform != "darwin":
        assert not N.apple_silicon()
        return
    r = subprocess.run(["/usr/sbin/sysctl", "-n", "hw.optional.arm64"], capture_output=True, text=True)
    assert N._hw_arm64() == (r.stdout.strip() == "1")


def test_translated_python_with_minimal_path_picks_native():
    """The review's case: Python under Rosetta, PATH=/usr/bin:/bin. Still Apple Silicon, still the native default."""
    cmd = _translated_python()
    if cmd is None:
        pytest.skip("needs Apple Silicon with Rosetta and /usr/bin/python3")
    code = (f"import sys; sys.path.insert(0, {ROOT!r}); from spice import ngspice as N; "
            "print(N.apple_silicon(), N.default_path())")
    r = subprocess.run(cmd + ["-c", code], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["True", N.default_path(native=True)]


def test_relative_override_is_one_file_for_every_call(tmp_path, monkeypatch):
    """A relative NGSPICE names a file relative to where the runner was started, for the batch call (run in the
    runner's directory), the version check (run anywhere) and the Rosetta check alike."""
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "ngspice"
    fake.write_text(STANDIN)
    fake.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    exe = N.path({"NGSPICE": "bin/ngspice"})
    assert exe == str(fake)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    assert N.call(exe, ["-b", "x.cir"], cwd=str(elsewhere))[0] == 0
    assert N.call("bin/ngspice", ["-b", "x.cir"], cwd=str(elsewhere))[0] == 0     # call() resolves the same way
    assert N.version(exe) == "ngspice-41"
    assert N.version("bin/ngspice") == "ngspice-41"


def test_bare_name_override_goes_through_path(tmp_path, monkeypatch):
    """NGSPICE=ngspice is looked up on PATH once; the Rosetta check sees that file (an x86_64 stand-in warns)."""
    monkeypatch.setattr(N, "apple_silicon", lambda *a: True)
    monkeypatch.setattr(N, "_checked", set())
    x86 = thin(tmp_path, X86)
    os.chmod(x86, 0o755)
    env = {"NGSPICE": "ngspice", "PATH": str(tmp_path)}
    assert N.path(env) == x86
    with pytest.warns(N.RosettaWarning):
        N.check(N.path(env))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(N, "_checked", set())
    with pytest.warns(N.RosettaWarning):                 # and call() resolves a bare name the same way
        with pytest.raises(OSError):                     # (the header-only stand-in cannot actually run)
            N.call("ngspice", ["--version"], cwd=None, timeout=10)


def test_x86_binary_in_the_native_prefix_is_refused(tmp_path, monkeypatch):
    """The default is never Rosetta: an x86_64 build installed in the native prefix is an error, not a warning."""
    monkeypatch.setattr(N, "apple_silicon", lambda *a: True)
    monkeypatch.setattr(N, "_checked", set())
    monkeypatch.setattr(N, "NATIVE_PREFIX", str(tmp_path))
    (tmp_path / "bin").mkdir()
    thin(tmp_path / "bin", X86)
    with pytest.raises(RuntimeError, match="native default prefix"):
        N.check(N.default_path())
    thin(tmp_path / "bin", ARM)
    N.check(N.default_path())                            # a native build passes


def test_interrupted_call_kills_ngspice(tmp_path):
    """Ctrl-C during a call (SIGINT to the runner; ngspice is in its own session, so it does not get one) kills and
    reaps ngspice before the KeyboardInterrupt propagates: nothing is left running."""
    pidfile = tmp_path / "pid"
    fake = tmp_path / "ngspice"
    fake.write_text(f'#!/bin/sh\necho $$ > "{pidfile}"\nexec sleep 600\n')
    fake.chmod(0o755)
    code = (f"import sys; sys.path.insert(0, {ROOT!r}); from spice import ngspice as N; "
            f"N.call({str(fake)!r}, ['-b', 'x.cir'], cwd={str(tmp_path)!r}, timeout=300)")
    runner = subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE, text=True)
    try:
        t0 = time.monotonic()
        while not (pidfile.exists() and pidfile.read_text().strip()):
            assert time.monotonic() - t0 < 30 and runner.poll() is None
            time.sleep(0.05)
        pid = int(pidfile.read_text())
        runner.send_signal(signal.SIGINT)
        _, err = runner.communicate(timeout=60)
    finally:
        if runner.poll() is None:
            runner.kill()
    assert "KeyboardInterrupt" in err
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


# PR #173 review, round 2: universal binaries from a translated Python, empty PATH entries.

ARCH_C = ('#include <stdio.h>\nint main(void){\n#if defined(__arm64__)\nputs("arm64");\n#else\nputs("x86_64");\n'
          '#endif\nreturn 0;}\n')


def test_argv(tmp_path):
    """argv(): on Apple Silicon a Python that is not arm64 starts a binary with an arm64 slice through arch -arm64;
    an arm64 Python, an x86_64-only binary, a script and other machines run the file directly."""
    uni = fat(tmp_path, [X86, ARM], name="uni")
    assert N.argv(uni, native=True, machine="x86_64") == ["/usr/bin/arch", "-arm64", uni]
    assert N.argv(uni, native=True, machine="arm64") == [uni]
    assert N.argv(uni, native=False, machine="x86_64") == [uni]
    assert N.argv(thin(tmp_path, ARM, name="arm"), native=True, machine="x86_64") == ["/usr/bin/arch", "-arm64",
                                                                                         str(tmp_path / "arm")]
    x86 = thin(tmp_path, X86, name="x86")
    assert N.argv(x86, native=True, machine="x86_64") == [x86]       # no arm64 slice: Rosetta (check() warns)
    script = tmp_path / "script"
    script.write_text(STANDIN)
    assert N.argv(str(script), native=True, machine="x86_64") == [str(script)]


def test_universal_default_from_translated_python_runs_arm64(tmp_path):
    """The review's case: a universal ngspice in the native default prefix, called through call(path()) from the system
    Python under Rosetta, runs as arm64 (the stand-in prints the slice it runs)."""
    cmd = _translated_python()
    if cmd is None:
        pytest.skip("needs Apple Silicon with Rosetta and /usr/bin/python3")
    (tmp_path / "bin").mkdir()
    src = tmp_path / "arch.c"
    src.write_text(ARCH_C)
    exe = tmp_path / "bin" / "ngspice"
    r = subprocess.run(["/usr/bin/cc", "-arch", "arm64", "-arch", "x86_64", "-o", str(exe), str(src)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip(f"cannot build a universal stand-in: {r.stderr[:200]}")
    assert N.macho_archs(str(exe)) == {"arm64", "x86_64"}
    code = (f"import sys; sys.path.insert(0, {ROOT!r}); from spice import ngspice as N; "
            f"N.NATIVE_PREFIX = {str(tmp_path)!r}; p = N.path({{}}); assert p == {str(exe)!r}, p; "
            f"print(N.call(p, [], cwd={str(tmp_path)!r})[1].strip())")
    r = subprocess.run(cmd + ["-c", code], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "arm64"
    direct = subprocess.run(cmd + ["-c", f"import subprocess; print(subprocess.run([{str(exe)!r}], "
                                         "capture_output=True, text=True).stdout.strip())"],
                            capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
    assert direct.stdout.strip() == "x86_64"     # what a plain launch from that Python does (the bug, for contrast)


def test_empty_path_entry_resolves_to_one_absolute_file(tmp_path, monkeypatch):
    """NGSPICE=ngspice with an empty PATH entry (the current directory): resolved to the absolute file in the directory
    the runner was started in, so a batch call in another directory (with its own `ngspice`) runs the same file as
    the version check."""
    for d, tag in (("start", "A"), ("batch", "B")):
        (tmp_path / d).mkdir()
        f = tmp_path / d / "ngspice"
        f.write_text(f'#!/bin/sh\necho "** ngspice-41 : stand-in {tag}"\n')
        f.chmod(0o755)
    monkeypatch.chdir(tmp_path / "start")
    env = {"NGSPICE": "ngspice", "PATH": ":/usr/bin:/bin"}
    exe = N.path(env)
    assert exe == str(tmp_path / "start" / "ngspice")
    assert N.resolve("ngspice", {"PATH": ".:/usr/bin"}) == exe          # a "." entry too
    monkeypatch.setenv("PATH", ":/usr/bin:/bin")
    for b in (exe, "ngspice"):                                          # resolved, or raw through call()
        assert "stand-in A" in N.call(b, ["-b", "x.cir"], cwd=str(tmp_path / "batch"))[1]
    assert N.version("ngspice") == "ngspice-41"


def test_bare_name_lookup_miss_fails_before_launch(tmp_path, monkeypatch):
    """PR #173 review, round 3: NGSPICE=ngspice not found from the start directory, PATH with an empty entry, and an
    x86_64 stand-in only in the batch directory. call() refuses before starting anything (Popen would otherwise search
    PATH again from the batch directory and run that file, silently, under Rosetta); the version check fails the same
    way; resolving the name (importing a runner) does not fail."""
    monkeypatch.setattr(N, "apple_silicon", lambda *a: True)
    monkeypatch.setattr(N, "_checked", set())
    (tmp_path / "start").mkdir()
    (tmp_path / "batch").mkdir()
    ran = tmp_path / "ran"
    stand_in = tmp_path / "batch" / "ngspice"
    stand_in.write_text(f'#!/bin/sh\ntouch "{ran}"\necho "** ngspice-41 : batch-directory stand-in"\n')
    stand_in.chmod(0o755)
    monkeypatch.chdir(tmp_path / "start")
    monkeypatch.setenv("PATH", ":/usr/bin:/bin")
    assert N.path({"NGSPICE": "ngspice", "PATH": ":/usr/bin:/bin"}) == "ngspice"    # deferred: no error yet
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(FileNotFoundError, match="not on PATH"):
            N.call("ngspice", ["-b", "x.cir"], cwd=str(tmp_path / "batch"))
        with pytest.raises(FileNotFoundError, match="not on PATH"):
            N.version("ngspice")
    assert not ran.exists()
