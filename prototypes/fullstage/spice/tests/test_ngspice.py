"""spice/ngspice.py (#126): which ngspice the reference runners use by default, the Rosetta check and the wall-clock
limit of the 12AX7 runner's calls. No ngspice needed: stand-in executables and synthetic Mach-O headers."""
import os
import struct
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
