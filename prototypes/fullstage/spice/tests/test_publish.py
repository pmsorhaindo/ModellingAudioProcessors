"""spice/publish.py, the reference-run publisher shared by spice/run_refs.py and spice6as6/run_refs.py (#130): pinned
readers across publications, atomic JSON under a killed writer, --clean, the case lock across a deleted lock file, and
the 12AX7 run_refs.py publishing through it. No ngspice: a stand-in executable writes the traces.
Run from prototypes/fullstage:  python -m pytest -q spice/tests
"""
import fcntl
import json
import os
import subprocess
import sys
import threading
import time
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from spice import publish as P  # noqa: E402 -- after the sys.path setup
from spice import run_refs as R  # noqa: E402 -- after the sys.path setup


def staged(o, c, payload):
    """A staged run of case c holding one file (its GENERATOR record = payload), as a writer leaves it."""
    st = P.Staging(o, c).__enter__()
    with open(os.path.join(st.path, P.GENERATOR), "w") as f:
        f.write(payload)
    return st


def publish(o, c, payload):
    st = staged(o, c, payload)
    try:
        return st.publish()
    finally:
        st.__exit__(None, None, None)


def runs(o, c):
    return sorted(n for n in os.listdir(o) if n.startswith(f"{c}_run_"))


# --- readers ------------------------------------------------------------------------------------------------------

def test_pinned_read_survives_two_publications(tmp_path):
    """#130 (1): a reader pins run A and, mid-read, B and C are published (neither waits for the read). It finishes
    reading A's files; C's prune skips A while pinned, and the next publication after the read deletes it."""
    o = str(tmp_path)
    publish(o, "koren", "A")
    with P.pinned(o, "koren") as d:
        a = os.path.basename(d)
        publish(o, "koren", "B")
        publish(o, "koren", "C")                           # would prune A (two generations back) if it were not pinned
        assert open(os.path.join(d, P.GENERATOR)).read() == "A"
        assert a in runs(o, "koren")
    assert open(os.path.join(P.run_dir(o, "koren"), P.GENERATOR)).read() == "C"
    publish(o, "koren", "D")
    assert a not in runs(o, "koren") and len(runs(o, "koren")) == 2   # D current, C superseded


def test_unpinned_read_loses_its_run_after_two_publications(tmp_path):
    """The failure #130 fixes, kept as the control: resolved without a pin (run_dir), two publications prune it."""
    o = str(tmp_path)
    publish(o, "koren", "A")
    d = P.run_dir(o, "koren")
    publish(o, "koren", "B")
    assert os.path.isdir(d)                                 # one publication: the superseded run is kept
    publish(o, "koren", "C")
    assert not os.path.exists(d)


def test_publication_prunes_only_its_own_run_directories(tmp_path):
    """PR #165 review, round 2: publish()'s pruning deletes only this publisher's run directories of the case (a run
    id and nothing after it, with a generator record). Run-shaped look-alikes already in <o> survive any number of
    publications: a backup <c>_run_<rid>_old/, an id with a suffix, a run-shaped directory with no record, a
    non-id name, and another case's run."""
    o = str(tmp_path)
    looks = [f"koren_run_{P.new_run_id()}_old", f"koren_run_{P.new_run_id()}x", f"koren_run_{P.new_run_id()}",
             "koren_run_backup", f"koren_x_run_{P.new_run_id()}"]
    for i, n in enumerate(looks):
        os.makedirs(os.path.join(o, n))
        open(os.path.join(o, n, P.GENERATOR if i != 2 else "notes.txt"), "w").write("theirs")
    first = publish(o, "koren", "A")
    for x in "BCD":
        publish(o, "koren", x)
    for n in looks:
        assert os.path.isdir(os.path.join(o, n)), n
    assert not os.path.exists(first)                           # the publisher's own old runs are still pruned
    with pytest.raises(ValueError, match="run id"):
        P.publish(staged(o, "koren", "E").path, o, "koren", "E")


def test_pin_waits_for_a_publisher_that_holds_the_case_lock(tmp_path):
    """A reader resolves the pointer and pins under the shared case lock: while a publisher holds the case lock
    (between rename and prune) the reader waits, then pins the run the publisher pointed at."""
    o = str(tmp_path)
    publish(o, "dz", "A")
    got = []
    with P.case_lock(o, "dz"):
        def read():
            with P.pinned(o, "dz") as d:
                got.append(open(os.path.join(d, P.GENERATOR)).read())
        t = threading.Thread(target=read)
        t.start()
        t.join(0.3)
        assert t.is_alive() and not got
    t.join(10)
    assert got == ["A"]


def test_pinned_with_nothing_published_raises(tmp_path):
    with pytest.raises(FileNotFoundError, match="no .current pointer"):
        with P.pinned(str(tmp_path), "koren"):
            pass


# --- atomic JSON --------------------------------------------------------------------------------------------------

KILLER = """
import os, signal, sys
sys.path.insert(0, {root!r})
from spice import publish as P
import json
path, how = sys.argv[1], sys.argv[2]
new = json.load(open(path))
new["op"]["va"] = -1.0
real_open = open
class Dying:                   # a file that is SIGKILLed after writing half of its first write
    def __init__(self, f):
        self.f = f
    def write(self, s):
        self.f.write(s[:len(s) // 2])
        self.f.flush()
        os.kill(os.getpid(), signal.SIGKILL)
    def __getattr__(self, k):
        return getattr(self.f, k)
    def __enter__(self):
        return self
    def __exit__(self, *a):
        self.f.close()
def dying_open(p, mode="r", *a, **k):
    f = real_open(p, mode, *a, **k)
    return Dying(f) if "w" in mode else f
if how == "mid-write":
    P.open = dying_open        # module global: shadows the builtin inside write_text
    P.write_json(path, new)
elif how == "before-replace":
    P.os.replace = lambda *a: os.kill(os.getpid(), signal.SIGKILL)
    P.write_json(path, new)
else:                          # the pre-#130 write, for the control
    with dying_open(path, "w") as f:
        json.dump(new, f, indent=1)
"""


def _kill_writer(tmp_path, how):
    ref = tmp_path / "reference_koren.json"
    before = open(os.path.join(ROOT, "spice", "reference_koren.json"), "rb").read()
    ref.write_bytes(before)
    script = tmp_path / "killer.py"
    script.write_text(KILLER.format(root=ROOT))
    r = subprocess.run([sys.executable, str(script), str(ref), how], capture_output=True, text=True, timeout=60)
    assert r.returncode == -9, r.stderr                      # SIGKILLed, no cleanup ran
    return ref, before


@pytest.mark.parametrize("how", ["mid-write", "before-replace"])
def test_killed_writer_leaves_the_previous_reference_whole(tmp_path, how):
    """#130 (2): a writer SIGKILLed half way through writing the new reference JSON, or after writing it but before
    os.replace, leaves the previous file byte for byte; only a *.tmp is left, which clean() removes once stale."""
    ref, before = _kill_writer(tmp_path, how)
    assert ref.read_bytes() == before and json.loads(before)["op"]["va"] > 0
    tmps = [n for n in os.listdir(tmp_path) if n.endswith(".tmp")]
    assert len(tmps) == 1 and tmps[0].startswith("reference_koren.json.")
    (tmp_path / "out").mkdir()
    def clean():                                            # as run_refs.clean: the references sit in the script dir
        return P.clean(str(tmp_path / "out"), lambda c: c == "koren", netlists=str(tmp_path))
    assert clean() == []                                    # too fresh: a live writer may be about to replace it
    old = time.time() - 2 * P.GRACE_S
    os.utime(tmp_path / tmps[0], (old, old))
    assert clean() == [str(tmp_path / tmps[0])] and ref.read_bytes() == before


def test_killed_plain_writer_truncates_the_reference(tmp_path):
    """Control: the pre-#130 json.dump(res, open(path, "w")) killed the same way leaves a truncated, unreadable file."""
    ref, before = _kill_writer(tmp_path, "plain")
    with pytest.raises(json.JSONDecodeError):
        json.loads(ref.read_bytes())


@pytest.mark.parametrize("name", ["spice/reference_koren.json", "spice/reference_dz.json",
                                  "spice6as6/reference_dual_0.45mA.json", "spice6as6/reference_dualg_T_0.5mA.json",
                                  "spice6as6/reference_dualg_T_0.5mA_burst8V.json"])
def test_write_json_writes_the_same_bytes_as_json_dump(tmp_path, name):
    """write_json changes how a reference is written, not what: re-writing a committed reference from its parsed
    content gives its exact bytes."""
    src = open(os.path.join(ROOT, name), "rb").read()
    P.write_json(str(tmp_path / "r.json"), json.loads(src))
    assert (tmp_path / "r.json").read_bytes() == src


# --- clean --------------------------------------------------------------------------------------------------------

def _age(path, s=2 * P.GRACE_S):
    t = time.time() - s
    os.utime(path, (t, t))


OWNS = {"koren", "dz", "dual_0.1ma", "dual_0.25ma", "dual_0.45ma", "dual_t_0.25ma"}.__contains__


def gen_netlist(path, target_dir):
    """A GENERATED netlist at `path` whose wrdata writes into target_dir (as run_refs' netlists do)."""
    open(path, "w").write(f"* GENERATED by spice/run_refs.py (test)\nR1 a 0 1k\n.control\nop\n"
                          f"wrdata {target_dir}/koren_op.txt v(a)\n.endc\n.end\n")
    return str(path)


def test_clean_removes_stale_files_and_keeps_the_current_run(tmp_path):
    """#130 (3): --clean removes a killed writer's staging directory (unlocked, old), a PR #128 one with no lock
    file, flat-layout traces, a superseded run, an orphan run directory and the lock of a case with nothing
    published, stale *.tmp files and dead writers' netlists of this output directory. It keeps each current run
    (re-readable after), a live staging directory and its netlist, a pinned run, the logs, fresh files of a writer
    that may still be running, and every file that is not the publisher's (PR #165 review: look-alike names of other
    cases or of no case; another output directory's netlists, live or dead)."""
    o = tmp_path / "out"
    o.mkdir()
    so = str(o)
    gone, keep = [], []
    publish(so, "koren", "prev")
    cur = publish(so, "koren", "cur")
    gone += [os.path.join(so, n) for n in runs(so, "koren") if os.path.join(so, n) != cur]   # 'prev'
    publish(so, "dz", "dz-prev")
    dz_cur = publish(so, "dz", "dz-cur")
    dz_prev = next(os.path.join(so, n) for n in runs(so, "dz") if os.path.join(so, n) != dz_cur)
    keep += [cur, dz_cur, dz_prev]
    orphan = o / f"koren_run_{P.new_run_id()}"                 # renamed, then its writer died before the pointer
    orphan.mkdir()
    (orphan / P.GENERATOR).write_text("orphan")
    gone.append(str(orphan))
    dead = staged(so, "koren", "killed")                       # its writer killed: lock released, directory left
    os.close(dead._fd)
    _age(dead.path)
    gone.append(dead.path)
    legacy = o / "_staging_dual_0.45ma_20261101T120000_123_abcdef01"     # PR #128's writer: no lock file
    legacy.mkdir()
    (legacy / "dual_0.45ma_op.txt").write_text("1 2")
    _age(legacy)
    gone.append(str(legacy))
    fresh = o / "_staging_dual_0.25ma_20261129t120000_1_abcdef02"         # unlocked but young: may be locking now
    fresh.mkdir()
    keep.append(str(fresh))
    live = staged(so, "dz", "running")                         # a live writer (lock held), however old
    _age(live.path)
    keep.append(live.path)
    for n in ("koren_op.txt", "koren_ac.txt", "koren_ac_20.txt", "koren_ac_20000.txt", "koren_sine_0.05.txt",
              "koren_burst.txt", "dual_0.45ma_burst_8v.txt", "dual_t_0.25ma_sine_8.txt"):
        (o / n).write_text("flat")
        gone.append(str(o / n))
    for n in ("koren_main_log.txt", "dual_0.45ma_burst_8v_log.txt", "notes.md"):
        (o / n).write_text("keep")
        keep.append(str(o / n))
    (o / "dual_0.1ma.lock").write_text("")                      # a case with nothing published
    gone.append(str(o / "dual_0.1ma.lock"))
    old_tmp, new_tmp = o / "koren.current.0123abcd.tmp", o / "dz.current.4567cdef.tmp"
    old_tmp.write_text("x")
    _age(old_tmp)
    new_tmp.write_text("x")
    gone.append(str(old_tmp))
    keep.append(str(new_tmp))
    # not the publisher's: no case, or not one of the caller's, or not of its forms (PR #165 review), all aged
    others = [o / "notes.tmp", o / "session.lock", o / "foo_op.txt", o / "notes.current.0123abcd.tmp",
              o / "bench_run_archive", o / f"bench_run_{P.new_run_id()}", o / f"_staging_notes_{P.new_run_id()}",
              o / f"koren_run_{P.new_run_id()}_old", o / f"koren_run_{P.new_run_id()}x"]
    for p in others:
        if "run" in p.name or p.name.startswith("_staging_"):
            p.mkdir()
            (p / P.GENERATOR).write_text("theirs")
        else:
            p.write_text("theirs")
        _age(p)
    keep += [str(p) for p in others]
    nd = tmp_path / "script"
    nd.mkdir()
    tight = tmp_path / "out_tight"
    tight.mkdir()
    stale_cir = gen_netlist(nd / f"_gen_out_koren_{dead.rid}_main.cir", f"{so}/{dead.name}")
    flat_cir = gen_netlist(nd / "_gen_out_koren_main.cir", so)                    # pre-#130 12AX7: flat out/
    tight_dead = gen_netlist(nd / f"_gen_out_tight_koren_{P.new_run_id()}_main.cir", f"{tight}/_staging_koren_x")
    for p in (stale_cir, flat_cir, tight_dead):
        _age(p)
    gone += [stale_cir, flat_cir]
    not_gen = nd / "_gen_notes.cir"                               # no GENERATED header
    not_gen.write_text(f"wrdata {so}/koren_op.txt v(a)\n")
    ref_tmp, other_tmp = nd / "reference_koren.json.0123abcd.tmp", nd / "notes.json.0123abcd.tmp"
    for p in (ref_tmp, other_tmp):
        p.write_text("{")
    for p in (not_gen, ref_tmp, other_tmp):
        _age(p)
    gone.append(str(ref_tmp))
    keep += [tight_dead, str(not_gen), str(other_tmp)]
    fd = os.open(os.path.join(dz_prev, P.RUN_LOCK), os.O_RDONLY | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_SH)                             # a reader has pinned dz's superseded run
    live_cir = str(nd / f"_gen_out_dz_{live.rid}_main.cir")
    tight_live = str(nd / f"_gen_out_tight_dz_{P.new_run_id()}_main.cir")   # PR #165 review, finding 1
    text = open(stale_cir).read()
    try:
        with P.netlist(live_cir, text.replace(dead.name, live.name)), \
                P.netlist(tight_live, text.replace(f"{so}/{dead.name}", f"{tight}/_staging_dz_y")):
            for p in (live_cir, tight_live):
                _age(p)
            removed = P.clean(so, OWNS, netlists=str(nd))
            assert removed == sorted(gone)
            for p in keep + [live_cir, tight_live]:
                assert os.path.exists(p), p
    finally:
        os.close(fd)
        live.__exit__(None, None, None)
    assert sorted(n for n in os.listdir(o) if n.endswith(".current")) == ["dz.current", "koren.current"]
    assert os.path.exists(o / "koren.lock") and os.path.exists(o / "dz.lock")
    with P.pinned(so, "koren") as d:                           # the current run is intact and readable
        assert d == cur and open(os.path.join(d, P.GENERATOR)).read() == "cur"
    assert P.clean(so, OWNS, netlists=str(nd)) == [dz_prev]    # unpinned now; nothing else left to remove
    assert P.clean(str(tight), OWNS, netlists=str(nd)) == [tight_dead]   # out_tight's own dead netlist


def test_output_dir_is_inside_the_script_directory(tmp_path):
    """The CLIs' --clean accepts only an output directory strictly inside the script's directory."""
    (tmp_path / "out").mkdir()
    assert P.output_dir(str(tmp_path), "out") == os.path.join(str(tmp_path), "out")
    for bad in (".", "..", "../x", "/tmp", str(tmp_path)):
        with pytest.raises(ValueError, match="only cleans output directories inside"):
            P.output_dir(str(tmp_path), bad)


def test_reference_is_written_only_from_the_current_run(tmp_path):
    """PR #165 review, finding 3: write_reference writes a case's canonical JSON from its current run only. A pinned
    reader of a superseded run, or a writer whose run was superseded before its write, warns and leaves the newer
    reference."""
    o, ref = str(tmp_path), str(tmp_path / "reference_koren.json")
    a = publish(o, "koren", "A")
    assert P.write_reference(o, "koren", a, ref, {"run": "A"})
    b = publish(o, "koren", "B")
    assert P.write_reference(o, "koren", b, ref, {"run": "B"})
    with pytest.warns(P.Superseded, match="superseded by koren_run_"):
        assert not P.write_reference(o, "koren", a, ref, {"run": "A"})
    assert json.load(open(ref)) == {"run": "B"}


def test_case_lock_survives_its_file_being_deleted(tmp_path):
    """clean() unlinks an orphan lock file while holding it. A locker that was waiting on the old file re-opens the
    path, so it and a later locker contend on one file instead of each holding a lock on a different one."""
    o = str(tmp_path)
    held = threading.Event()
    with P.case_lock(o, "koren"):
        def waiter():
            with P.case_lock(o, "koren"):
                held.set()
                time.sleep(0.5)
        t = threading.Thread(target=waiter)
        t.start()
        time.sleep(0.2)
        os.remove(os.path.join(o, "koren.lock"))               # as clean() does, while holding it
    assert held.wait(10)
    with pytest.raises(BlockingIOError):                       # the waiter holds the file the path now names
        with P.case_lock(o, "koren", fcntl.LOCK_EX | fcntl.LOCK_NB):
            pass
    t.join(10)
    with P.case_lock(o, "koren", fcntl.LOCK_EX | fcntl.LOCK_NB):
        pass


# --- the 12AX7 run_refs.py publishes through it (#130, 4) ---------------------------------------------------------

# Stand-in ngspice for spice/run_refs.py: writes parseable traces into every wrdata target of the netlist (cwd spice/),
# including the sines its 'main' writes through `foreach A ...` / `set fn = ..._{$A}.txt`; exits $FAKE_STATUS on
# the analysis named $FAKE_FAIL (else 0), after writing; writes nothing, and exits 0, for a netlist whose path holds
# $FAKE_SKIP.
FAKE_NGSPICE = """#!{python}
import os, sys
import numpy as np
if sys.argv[1] == "--version":
    print("** ngspice-41 : stand-in")
    sys.exit(0)
def pairs(t, cols):
    return np.column_stack([c for x in cols for c in (t, x)])
amps, targets = [], []
for ln in open(sys.argv[2]):
    tok = ln.split()
    if tok[:1] == ["foreach"]:
        amps = tok[2:]
    elif tok[:3] == ["set", "fn", "="]:
        targets += [(tok[3].replace("{{$A}}", a), 3) for a in amps]
    elif tok[:1] == ["wrdata"] and "$" not in tok[1]:
        targets.append((tok[1], len(tok) - 2))
if os.environ.get("FAKE_SKIP") and os.environ["FAKE_SKIP"] in sys.argv[2]:
    targets = []
for p, nv in targets:
    b = os.path.basename(p)     # classify by file name: the run directory's random id can hold "_ac" (PR #172)
    if b.endswith("_op.txt"):
        d = pairs(np.zeros(1), [float(os.environ["FAKE_VA"])] + [1.0] * (nv - 1))
    elif "_ac" in b:
        f = np.logspace(0, 5, 11) if b.endswith("_ac.txt") else np.array([float(b.rsplit("_", 1)[1][:-4])])
        d = np.column_stack([f, np.full_like(f, 20.0), f, np.zeros_like(f)])
    elif "_sine_" in b:
        t = np.arange(0.3, 0.5, 1e-5)
        d = pairs(t, [np.sin(2 * np.pi * 1000 * t), 0 * t, 0 * t])
    else:
        t = np.arange(0.0, 0.12, 1e-5)
        d = pairs(t, [-1.0 - 0.2 * ((t > 0.01) & (t < 0.03)), 0 * t, 0 * t, 0 * t])
    np.savetxt(p, d)
fail = os.environ.get("FAKE_FAIL")
sys.exit(int(os.environ.get("FAKE_STATUS", "1")) if fail and sys.argv[2].endswith(f"_{{fail}}.cir") else 0)
"""


def as_json(x):
    return json.loads(json.dumps(x))


@pytest.fixture
def fake12(tmp_path, monkeypatch):
    fake = tmp_path / "ngspice"
    fake.write_text(FAKE_NGSPICE.format(python=sys.executable))
    fake.chmod(0o755)
    monkeypatch.setattr(R, "NGSPICE", str(fake))
    out = str(tmp_path / "out")

    def run(va, fail=""):
        monkeypatch.setenv("FAKE_VA", str(va))
        monkeypatch.setenv("FAKE_FAIL", fail)
        return R.run("koren", out=out, write=False)
    return out, run


def test_12ax7_run_publishes_a_run_directory(fake12):
    """spice/run_refs.run stages, analyses in place and publishes out/koren_run_<id>/ with its generator record; the
    pointer names it, nothing is written flat into out/ but the logs, and --analyse-only re-reads it pinned."""
    out, run = fake12
    res = run(150.0)
    d = R.run_dir("koren", out)
    gen = json.load(open(os.path.join(R.HERE, d, P.GENERATOR)))
    assert res["op"]["va"] == 150.0 and d.endswith(gen["run_id"]) and as_json(res["generator"]) == gen
    assert gen["ngspice"].startswith("ngspice-41") and gen["solver"] == R.SOLVER
    assert sorted(os.listdir(os.path.join(R.HERE, d))) == sorted(
        [P.GENERATOR, P.RUN_LOCK, "koren_op.txt", "koren_ac.txt", "koren_ac_20.txt", "koren_ac_20000.txt",
         "koren_burst.txt"] + [f"koren_sine_{a}.txt" for a in R.AMPS])
    flat = sorted(n for n in os.listdir(out) if not n.startswith("koren_run_"))
    assert flat == ["koren.current", "koren.lock", "koren_burst_log.txt", "koren_main_log.txt"]
    assert as_json(R.analyse_published("koren", out, write=False)) == as_json(res)
    # this run's netlists only (run_refs names them by the whole out path): under pytest-xdist another test's run,
    # whose out is also tmp_path/"out", can hold its own _gen_ netlist in spice/ at this moment
    assert not [f for f in os.listdir(R.HERE) if f.startswith(f"_gen_{out.replace('/', '_')}_")]


def test_12ax7_publication_keeps_a_backup_run_directory(fake12):
    """PR #165 review, round 2: a local backup out/koren_run_<id>_old/ (a copy of a run, record included) is not
    pruned by 12AX7 publications, however many; the 12AX7 runner never deleted anything in out/ before #130."""
    out, run = fake12
    os.makedirs(out)
    backup = os.path.join(out, f"koren_run_{P.new_run_id()}_old")
    os.makedirs(backup)
    open(os.path.join(backup, P.GENERATOR), "w").write("{}")
    for va in (150.0, 151.0, 152.0):
        run(va)
    assert os.path.isfile(os.path.join(backup, P.GENERATOR)) and len(runs(out, "koren")) == 3   # 2 runs + backup


def test_12ax7_failed_run_publishes_nothing(fake12):
    """A 12AX7 rerun whose burst fails after main wrote its traces leaves the published run current and whole, and no
    staging directory (before #130 it overwrote out/koren_*.txt in place)."""
    out, run = fake12
    run(150.0)
    d = R.run_dir("koren", out)
    files = {f: open(os.path.join(R.HERE, d, f), "rb").read() for f in os.listdir(os.path.join(R.HERE, d))}
    with pytest.raises(RuntimeError, match="ngspice failed on burst"):
        run(151.0, fail="burst")
    assert R.run_dir("koren", out) == d
    assert {f: open(os.path.join(R.HERE, d, f), "rb").read() for f in os.listdir(os.path.join(R.HERE, d))} == files
    assert R.analyse_published("koren", out, write=False)["op"]["va"] == 150.0
    assert not [n for n in os.listdir(out) if n.startswith(P.STAGING)]


def test_12ax7_analyse_only_does_not_overwrite_a_newer_reference(fake12, tmp_path, monkeypatch):
    """PR #165 review, finding 3, for the 12AX7: an --analyse-only read (write=True) pinned to run A while B and C are
    published and write their references returns A's result but leaves C's reference."""
    out, run = fake12
    ref = str(tmp_path / "reference_koren.json")
    monkeypatch.setattr(R, "ref_file", lambda model: ref)
    run(150.0)
    load, during = R.load_wrdata, []
    def load_during_publications(fn, n):
        if not during:
            during.append(fn)
            for va in (151.0, 152.0):
                monkeypatch.setenv("FAKE_VA", str(va))
                R.run("koren", out=out, write=True)
        return load(fn, n)
    monkeypatch.setattr(R, "load_wrdata", load_during_publications)
    with pytest.warns(P.Superseded):
        res = R.analyse_published("koren", out, write=True)
    assert during and res["op"]["va"] == 150.0 and json.load(open(ref))["op"]["va"] == 152.0


def test_12ax7_clean_removes_the_pre_130_flat_layout(fake12):
    """The pre-#130 12AX7 layout (traces straight in out/) is removed by --clean; the published run stays current."""
    out, run = fake12
    run(150.0)
    for n in ("koren_op.txt", "koren_ac.txt", "koren_sine_8.txt", "koren_burst.txt", "dz_op.txt"):
        open(os.path.join(out, n), "w").write("flat")
    removed = R.clean(out)
    assert sorted(os.path.basename(p) for p in removed) == ["dz_op.txt", "koren_ac.txt", "koren_burst.txt",
                                                            "koren_op.txt", "koren_sine_8.txt"]
    assert R.analyse_published("koren", out, write=False)["op"]["va"] == 150.0


def test_convergence_burst_reads_only_traces_its_own_runs_wrote(fake12, tmp_path, monkeypatch):
    """PR #172 review: spice/run_refs.convergence_burst (the 12AX7 TIGHT check) runs each burst in a fresh directory.
    After a successful report, a rerun whose TIGHT-tolerance ngspice exits 0 without writing its trace raises, and the
    report stays as it was (it is written only once every run has succeeded)."""
    monkeypatch.setenv("FAKE_VA", "150")
    out = str(tmp_path / "tight")
    ref = tmp_path / "reference_dz.json"
    ref.write_text(json.dumps(dict(generator=dict(ngspice="ngspice-41"),
                                   burst=R.burst_run("dz", R.SOLVER, out, "seed"))))
    report = tmp_path / "convergence_dz_burst.json"
    monkeypatch.setattr(R, "ref_file", lambda model: str(ref))
    monkeypatch.setattr(R, "CONVERGENCE_FILE", str(report))
    rec = R.convergence_burst(out=out)
    assert set(rec["runs"]) == {"committed", *R.TIGHT} and all(r["vs_reference"]["min_rel"] == 0.0
                                                               for r in rec["runs"].values())
    before = report.read_bytes()
    monkeypatch.setenv("FAKE_SKIP", "dz_tol_")                 # exit 0, no trace, for the TIGHT tolerance run only
    with pytest.raises(RuntimeError, match="trace missing"):
        R.convergence_burst(out=out)
    assert report.read_bytes() == before
