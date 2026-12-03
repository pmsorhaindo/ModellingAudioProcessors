"""Generate every ngspice netlist of the stage, run both references and write reference_<model>.json.

  model 'koren' : Koren 12AX7 'NEW MODEL' (models/12ax7_koren.lib, fetched)  -> reference (i)
  model 'dz'    : Dempwolf-Zoelzer subckt with the DK model's params (models_dz/dz_12ax7.inc) -> (ii)
Analyses: 'main'  = .op; .ac 1 Hz-100 kHz (AC_GRID, plus the band edges AC_EDGES_HZ); 1 kHz sines at 0.05/0.5/2/8 V
          peak for 500 ms (analysed 400-500 ms);
          'burst' = 4 V 1 kHz tone burst 10-30 ms, 120 ms.

Single source of truth (#4): netlist() builds every netlist from dk/circuit.VALUES (component values), ELEMENTS
(topology, the same as circuit.netlist()), SOLVER (options and time step) and NGBEHAVIOR (.spiceinit). Only the
valve line (.include and subckt name) differs between the models. spice/stage_12ax7.cir is the koren 'main'
netlist, written by --write-netlist for reading or running by hand and marked GENERATED.
spice/tests/test_netlists.py parses the generated netlists and fails if they diverge from VALUES or SOLVER.

Solver settings are the SOLVER constant below (tight, #5); each reference JSON records them, the ngspice
version and the analysis parameters under "generator". The ngspice binary is $NGSPICE, default the native arm64
ngspice 41 on Apple Silicon (spice/build_ngspice.sh, #126), else <prototypes/fullstage>/.ngenv/bin/ngspice (the
conda-forge ngspice=41 env); see spice/ngspice.py and spice/README.md. Every call has a wall-clock limit,
$NGSPICE_TIMEOUT_S (default 4 h).
Usage: python spice/run_refs.py [koren] [dz]      (both if none given; ~2 min each, run in parallel)
       python spice/run_refs.py --write-netlist   (rewrites spice/stage_12ax7.cir only; no ngspice needed)
       python spice/run_refs.py --analyse-only [koren] [dz]   (re-analyse the published runs in out/; no ngspice)
       python spice/run_refs.py --clean           (remove killed / superseded runs' leftovers from out/, #130)
       python spice/run_refs.py --convergence-burst   (#167: the dz burst at the committed SOLVER and the TIGHT variants
                                                  into out_tight/ -> spice/convergence_dz_burst.json; ~minutes)
Raw output is published as spice6as6/run_refs.py's (#130): one staged, analysed-in-place, immutable run directory per
run, out/<model>_run_<id>/, named by the pointer out/<model>.current; readers pin the run they read; the reference
JSON is replaced atomically. See spice/publish.py (fcntl.flock locks: POSIX only, keep out/ on a local disk).
"""
import json
import os
import sys
import tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from analysis import (load_wrdata, resample_uniform, harmonics, thd, db_rel, cycle_mean, cycle_mean_at,  # noqa: E402
                      integer_period, recovery_tau)    # after the sys.path setup
from dk.circuit import VALUES  # noqa: E402 -- after the sys.path setup
from spice import publish as P  # noqa: E402 -- after the sys.path setup
from spice import ngspice as N  # noqa: E402 -- after the sys.path setup
from spice.publish import GENERATOR, write_json, Superseded  # noqa: E402,F401 -- after the sys.path setup; re-exported

NGSPICE = N.path()      # $NGSPICE, else native arm64 on Apple Silicon, else .ngenv (spice/ngspice.py, #126)
NGSPICE_TIMEOUT_S = N.TIMEOUT_S
MODELS = {"koren": (".include models/12ax7_koren.lib", "12AX7"),
          "dz": (".include models_dz/dz_12ax7.inc", "DZ12AX7")}
ANALYSES = ["main", "burst"]
AMPS = ["0.05", "0.5", "2", "8"]
# ngspice solver settings (#5). The first references used reltol 1e-4, vntol 1e-7, a 2 us max step: their
# harmonics near -100 dBc were only good to ~0.1 dB, so they could not support 0.1 dB limits. These are
# 100x tighter in reltol and 4x finer in time. Convergence check (spice/RESULTS.md, v3): 10x tighter tolerances
# and a 0.25 us step move no harmonic above -90 dBc by more than 2e-4 dB, the op point not at all and the burst
# metrics by <= 3.1e-7 relative (rerun for #167: TIGHT, convergence_burst). Trapezoidal integration is ngspice's
# default.
SOLVER = dict(reltol=1e-6, abstol=1e-14, vntol=1e-9, chgtol=1e-16, method="trap", tstep=0.5e-6, tmax=0.5e-6)
NGBEHAVIOR = "psa"     # .spiceinit: PSpice compatibility, needed for Koren's PWRS() and B-source syntax
SINE = dict(f0=1e3, t_stop=0.5, t_save=0.3, fs_resample=1e6, ncycles=100)   # analysed: last 100 cycles
BURST = dict(amp=4.0, t_on=10e-3, t_off=30e-3, t_stop=0.12)
AC_GRID = dict(points_per_decade=50, f_start=1.0, f_stop=100e3)
# Exact edges of the 20 Hz-20 kHz small-signal criterion (#38): the 50/decade grid's in-band points run from
# 20.9 Hz to 19.95 kHz, so the band edge, where the warping error peaks, was never evaluated. Merged into "ac".
AC_EDGES_HZ = (20.0, 20000.0)
NETLIST_FILE = os.path.join(HERE, "stage_12ax7.cir")      # committed copy of netlist("koren", "main")

# Passive elements in netlist order: (SPICE name = circuit.VALUES key, node+, node-). Same topology as
# dk/circuit.netlist(); the valve sits between Rgs and Ra as XV1 (plate grid cathode), its inter-electrode
# capacitances (VALUES CCG/CGP/CCP) are inside the subckt.
ELEMENTS = [("Rs", "src", "in1"), ("Cin", "in1", "gl"), ("Rg", "gl", "0"), ("Rgs", "gl", "g"),
            ("Ra", "ht", "a"), ("Rk", "k", "0"), ("Ck", "k", "0"), ("Cout", "a", "out"), ("Rl", "out", "0")]
VALVE_AFTER = "Rgs"
HEADER = """* GENERATED by spice/run_refs.py ({model}, {analysis}) -- do not edit; change dk/circuit.VALUES or
* run_refs.SOLVER and run `python spice/run_refs.py --write-netlist`. spice/tests/test_netlists.py checks it.
* One-stage 12AX7 common-cathode stage. Component values: dk/circuit.VALUES (example values, NOT Culture
* Vulture values; sources in dk/circuit.py).
* Valve: {valve}.
* Solver: {solver}.
* .spiceinit sets ngbehavior={ngbehavior}.
"""
VALVES = {"koren": "Norman Koren \"12AX7 NEW MODEL\" (fetched by models/fetch_models.sh, not redistributed)",
          "dz": "Dempwolf-Zoelzer behavioural subckt with the DK model's params (models_dz/dz_12ax7.inc)"}
_PREFIXES = [(1e6, "Meg"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "u"), (1e-9, "n"), (1e-12, "p")]


def spice_num(x):
    """x in SPICE engineering notation, e.g. 22e-9 -> '22n', 1e6 -> '1Meg', 300 -> '300' (12 significant digits)."""
    if x == 0:
        return "0"
    scale, suffix = next(((s, p) for s, p in _PREFIXES if abs(x) >= s * (1 - 1e-12)), _PREFIXES[-1])
    return f"{x / scale:.12g}{suffix}"


def netlist(model, analysis, out="out", values=VALUES, solver=SOLVER):
    """The complete ngspice netlist (text) of `analysis` ('main' or 'burst') for `model`; wrdata goes to `out`/."""
    inc, sub = MODELS[model]
    ts, tm = f"{solver['tstep']:g}", f"{solver['tmax']:g}"
    f0 = f"{SINE['f0']:g}"
    if analysis == "main":
        vin = f"Vin src 0 DC 0 AC 1 SIN(0 {AMPS[0]} {f0})"
        g = AC_GRID
        edges = "".join(f"ac lin 1 {spice_num(fe)} {spice_num(fe)}\n"
                        f"wrdata {out}/{model}_ac_{fe:g}.txt db(v(out)) ph(v(out))\n" for fe in AC_EDGES_HZ)
        control = f"""op
let ia = -i(VHT)
wrdata {out}/{model}_op.txt v(a) v(k) v(g) v(gl) ia
ac dec {g['points_per_decade']} {spice_num(g['f_start'])} {spice_num(g['f_stop'])}
wrdata {out}/{model}_ac.txt db(v(out)) ph(v(out))
{edges}foreach A {' '.join(AMPS)}
  alter @Vin[sin] = [ 0 $A {f0} ]
  tran {ts} {SINE['t_stop']:g} {SINE['t_save']:g} {tm}
  set fn = {out}/{model}_sine_{{$A}}.txt
  wrdata $fn v(out) v(g) v(k)
end"""
    elif analysis == "burst":
        b = BURST
        vin = f"Bin src 0 V = {b['amp']:g}*sin(2*3.14159265*{f0}*time)*((time>{b['t_on']:g})&(time<{b['t_off']:g}))"
        control = f"""tran {ts} {b['t_stop']:g} 0 {tm}
wrdata {out}/{model}_burst.txt v(g) v(k) v(out) v(gl)"""
    else:
        raise ValueError(f"unknown analysis {analysis!r}")
    lines = [inc, f"VHT ht 0 DC {spice_num(values['HT'])}", vin]
    for name, p, q in ELEMENTS:
        lines.append(f"{name:<3} {p} {q} {spice_num(values[name])}")
        if name == VALVE_AFTER:
            lines.append(f"XV1 a g k {sub}")
    lines.append(" ".join([".options"] + [f"{k}={solver[k]:g}" for k in ("reltol", "abstol", "vntol", "chgtol")]
                          + [f"method={solver['method']}"]))
    hdr = HEADER.format(model=model, analysis=analysis, valve=VALVES[model], ngbehavior=NGBEHAVIOR,
                        solver=", ".join(f"{k}={v:g}" if isinstance(v, float) else f"{k}={v}"
                                         for k, v in solver.items()))
    return hdr + "\n".join(lines) + "\n\n.control\n" + control + "\n.endc\n.end\n"


def spiceinit():
    """The .spiceinit ngspice reads from spice/; must match NGBEHAVIOR (checked, not rewritten)."""
    txt = open(os.path.join(HERE, ".spiceinit")).read().strip()
    if txt != f"set ngbehavior={NGBEHAVIOR}":
        raise RuntimeError(f"spice/.spiceinit is {txt!r}, expected 'set ngbehavior={NGBEHAVIOR}'")
    return txt


def write_netlist(fn=NETLIST_FILE):
    open(fn, "w").write(netlist("koren", "main"))
    return fn


def ngspice(args, timeout=None):
    """(returncode, stdout + stderr) of `ngspice args` in spice/, killed past `timeout` s (NGSPICE_TIMEOUT_S) with
    TimeoutError (spice/ngspice.call(), as spice6as6/run_refs.ngspice)."""
    return N.call(NGSPICE, args, HERE, NGSPICE_TIMEOUT_S if timeout is None else timeout)


def ngspice_version():
    return N.version(NGSPICE)


def run(model, solver=SOLVER, out="out", write=True):
    """Simulate `model` with `solver` settings into spice/<out>/ and analyse it; write=True (re)writes
    the committed reference_<model>.json, write=False is for convergence studies.
    Published as spice/publish.py (#130): ngspice writes into a staging directory, which is analysed in place (a
    missing trace fails the run) before it becomes the current run out/<model>_run_<id>/; a failed run publishes
    nothing and leaves the current run whole. The case of a 12AX7 run is its model name."""
    o = os.path.join(HERE, out)
    os.makedirs(o, exist_ok=True)
    init = spiceinit()
    with P.Staging(o, model) as st:
        stage = os.path.join(out, st.name)                 # relative to HERE, as `out` (or absolute)
        for name in ANALYSES:
            fn = os.path.join(HERE, f"_gen_{out.replace('/', '_')}_{model}_{st.rid}_{name}.cir")   # unique per run
            with P.netlist(fn, netlist(model, name, out=stage, solver=solver)):   # held while ngspice runs
                code, log = ngspice(["-b", fn])
            open(os.path.join(o, f"{model}_{name}_log.txt"), "w").write(log)
            if code != 0:
                raise RuntimeError(N.failure(f"{name} ({model})", code, log, f"{o}/{model}_{name}_log.txt"))   # #174
        gen = dict(script="spice/run_refs.py", ngspice=ngspice_version(), solver=solver, sine=SINE, burst=BURST,
                   ac=dict(AC_GRID, edges_hz=AC_EDGES_HZ), spiceinit=init, run_id=st.rid)
        write_json(os.path.join(st.path, GENERATOR), gen)
        res = analyse(model, stage, gen, False)            # every trace present and readable, or raise
        st.publish()
    if write:      # only while this run is still current (a run superseded before its write warns, writes nothing)
        P.write_reference(o, model, st.published, ref_file(model), res)
    return res


def ref_file(model):
    return os.path.join(HERE, f"reference_{model}.json")


def run_dir(model, out="out"):
    """The current published run directory of `model`, relative to HERE as `out` (not pinned); None if none."""
    name = P.current(os.path.join(HERE, out), model)
    return None if name is None else os.path.join(out, name)


def analyse_published(model, out="out", write=True):
    """--analyse-only: re-analyse the current published run with its own generator record, pinned for the whole read
    (publish.pinned). FileNotFoundError if nothing is published."""
    o = os.path.join(HERE, out)
    with P.pinned(o, model) as run:
        d = os.path.join(out, os.path.basename(run))
        res = analyse(model, d, json.load(open(os.path.join(HERE, d, GENERATOR))), False)
    if write:      # only if the pinned run is still current: never a superseded run's over a newer reference
        P.write_reference(o, model, run, ref_file(model), res)
    return res


def clean(out="out"):
    """--clean: remove the leftovers of killed and superseded runs, and the pre-#130 flat-layout traces, from
    spice/<out>/, and this script's stale netlists (publish.clean)."""
    return P.clean(os.path.join(HERE, out), lambda c: c in MODELS, netlists=HERE)


def analyse(model, out="out", generator=None, write=True):
    o = os.path.join(HERE, out)
    op = np.loadtxt(os.path.join(o, f"{model}_op.txt"))   # (scale, value) pairs, no header
    va, vk, vg, vgl, ia = op[1], op[3], op[5], op[7], op[9]
    ac = np.vstack([np.loadtxt(os.path.join(o, fn), ndmin=2) for fn in
                    [f"{model}_ac.txt"] + [f"{model}_ac_{fe:g}.txt" for fe in AC_EDGES_HZ]])
    ac = ac[np.argsort(ac[:, 0], kind="stable")]
    res = dict(model=model, generator=generator, op=dict(va=va, vk=vk, vg=vg, vgl=vgl, ia=ia, vgk=vg - vk),
               ac=dict(f=ac[:, 0].tolist(), db=ac[:, 1].tolist()), sine={})
    for a in AMPS:
        t, v = load_wrdata(os.path.join(o, f"{model}_sine_{a}.txt"), 3)
        _, y = resample_uniform(t, v[:, 0], SINE["fs_resample"], SINE["t_save"], SINE["t_stop"])
        h = harmonics(y, SINE["fs_resample"], SINE["f0"], SINE["ncycles"])
        res["sine"][a] = dict(H_peak_V=h[:5].tolist(), H_dBc=db_rel(h)[:5].tolist(), thd_pct=100 * thd(h))
    t, v = load_wrdata(os.path.join(o, f"{model}_burst.txt"), 4)
    tu, g = resample_uniform(t, v[:, 0], 1e6, 0.0, BURST["t_stop"])
    _, k = resample_uniform(t, v[:, 1], 1e6, 0.0, BURST["t_stop"])
    res["burst"] = burst_metrics(tu, g - k)
    if write:   # committed reference data
        write_json(ref_file(model), res)
    return res


# The TIGHT convergence variants of spice/RESULTS.md (v3, #5): each against the committed SOLVER. #167 reran their
# bursts to rescore the burst column with the full-window shift (analysis.burst_shift); convergence_burst() keeps each
# run's whole burst record, so a later metric change can be rescored without ngspice.
TIGHT_TOL = dict(reltol=1e-7, abstol=1e-15, vntol=1e-10, chgtol=1e-17)
TIGHT_STEP = dict(tstep=0.25e-6, tmax=0.25e-6)
TIGHT = {"tol": dict(SOLVER, **TIGHT_TOL), "step": dict(SOLVER, **TIGHT_STEP),
         "both": dict(SOLVER, **TIGHT_TOL, **TIGHT_STEP)}
CONVERGENCE_FILE = os.path.join(HERE, "convergence_dz_burst.json")


def burst_run(model, solver, out, name="burst"):
    """burst_metrics of a burst-only ngspice run of `model` with `solver`, traces in a fresh directory
    spice/<out>/<model>_<name>_<random>/ (scratch, not published: a convergence study, never a reference), so the run
    can only read a trace it wrote itself (PR #172 review: a fixed directory let an ngspice exit 0 without a trace read
    an earlier run's). Raises if ngspice fails or writes no trace."""
    o = os.path.join(HERE, out)
    os.makedirs(o, exist_ok=True)
    spiceinit()
    d = tempfile.mkdtemp(prefix=f"{model}_{name}_", dir=o)
    rel = d if os.path.isabs(out) else os.path.relpath(d, HERE)      # wrdata paths are relative to spice/
    fn = os.path.join(d, f"{model}_burst.cir")
    open(fn, "w").write(netlist(model, "burst", out=rel, solver=solver))
    code, log = ngspice(["-b", fn])                  # #126: bounded by NGSPICE_TIMEOUT_S
    open(os.path.join(d, f"{model}_burst_log.txt"), "w").write(log)
    trace = os.path.join(d, f"{model}_burst.txt")
    if code != 0 or not os.path.exists(trace):
        raise RuntimeError(N.failure(f"the burst ({model}, {name}: trace "
                                     f"{'written' if os.path.exists(trace) else 'missing'})", code, log,
                                     f"{d}/{model}_burst_log.txt"))
    t, v = load_wrdata(trace, 4)
    tu, g = resample_uniform(t, v[:, 0], 1e6, 0.0, BURST["t_stop"])
    _, k = resample_uniform(t, v[:, 1], 1e6, 0.0, BURST["t_stop"])
    return burst_metrics(tu, g - k)


TOOLCHAIN_TOL = 1e-10     # the committed-SOLVER rerun's largest burst criterion against the reference


def convergence_burst(model="dz", out="out_tight", variants=TIGHT):
    """--convergence-burst (#167): the burst of `model` at the committed SOLVER and at each TIGHT variant, each compared
    with the committed reference by dk/validate.burst_compare (the shift at 29.0 ms, the tail tau, the trajectory, and
    the pre-#167 straddle shift and padded crossing). The committed-SOLVER run is the toolchain check: a different
    build of the same ngspice need not be bit-identical, but every burst criterion must agree within TOOLCHAIN_TOL
    (else RuntimeError and nothing is written); it is recorded as "committed", the floor of the TIGHT figures. Writes
    CONVERGENCE_FILE, with each run's whole burst record, only once every run has succeeded (a failed run raises and
    leaves the previous record as it was)."""
    from dk.validate import burst_compare        # here: dk.validate imports this module
    ref = json.load(open(ref_file(model)))
    keys = ("min_rel", "straddle_min_rel", "tau_rel", "traj_rel")
    rec = dict(model=model, script="spice/run_refs.py --convergence-burst", ngspice=ngspice_version(),
               reference_ngspice=ref["generator"]["ngspice"], toolchain_tol=TOOLCHAIN_TOL, runs={})
    for name, solver in dict(committed=SOLVER, **variants).items():
        b = burst_run(model, solver, out, name)
        c = burst_compare(b, ref["burst"])
        if name == "committed" and not all(c[k] < TOOLCHAIN_TOL for k in keys if c[k] is not None):   # None: the
            # reference has no recovery time, so there is none to compare (burst_compare's tau_untested)
            raise RuntimeError(f"{NGSPICE} at the committed SOLVER does not reproduce reference_{model}.json's burst "
                               f"within {TOOLCHAIN_TOL:g}: {({k: c[k] for k in keys})}")
        rec["runs"][name] = dict(solver=solver, vs_reference=c, burst=b)
    write_json(CONVERGENCE_FILE, rec)
    return rec


def burst_metrics(t, vgk, f0=1e3):
    """The burst record of a uniformly sampled Vgk trace. traj_vgk: the cycle mean at each 0.5 ms grid time;
    at an integer period (fs / f0) interpolated from analysis.cycle_mean as before #171, otherwise (#171) its window
    evaluated at the grid time itself (analysis.cycle_mean_at)."""
    fs = 1.0 / (t[1] - t[0])
    b = cycle_mean(vgk, fs, f0)
    rest = float(np.mean(b[(t > 2e-3) & (t < 9e-3)]))
    m = (t > 10.5e-3) & (t < 119e-3)
    i = np.argmin(b[m])
    tau = recovery_tau(t, b, 30.5e-3, rest)
    tg = np.arange(0.0, 0.119, 0.5e-3)          # trajectory on a 0.5 ms grid for shape comparison
    traj = np.interp(tg, t, b) if integer_period(fs, f0) else cycle_mean_at(vgk, fs, f0, (tg - t[0]) * fs)
    return dict(rest_vgk=rest, min_vgk=float(b[m][i]), t_min=float(t[m][i]), recovery_tau_s=tau,
                traj_t=tg.tolist(), traj_vgk=traj.tolist())


if __name__ == "__main__":
    if sys.argv[1:] == ["--write-netlist"]:
        print("wrote", write_netlist())
        sys.exit(0)
    if sys.argv[1:] == ["--convergence-burst"]:
        for k, v in convergence_burst()["runs"].items():
            print(k, {m: v["vs_reference"][m] for m in ("min_rel", "straddle_min_rel", "tau_rel", "padded_tau_rel",
                                                        "traj_rel")})
        sys.exit(0)
    if sys.argv[1:2] == ["--clean"]:
        for p in clean():
            print("removed", os.path.relpath(p, HERE))
        sys.exit(0)
    args = [a for a in sys.argv[1:] if a != "--analyse-only"]
    for mdl in args or list(MODELS):
        r = analyse_published(mdl) if "--analyse-only" in sys.argv[1:] else run(mdl)
        print(mdl, r["op"], {a: round(s["thd_pct"], 3) for a, s in r["sine"].items()},
              {k: r["burst"][k] for k in ("rest_vgk", "min_vgk", "t_min", "recovery_tau_s")})
