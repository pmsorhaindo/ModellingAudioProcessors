"""Compare the ADAA research renders with same-model ngspice records (#136).

--rescore (#167): re-render the committed adaa_results.json validation rows that hold a burst comparison and rewrite
only their burst comparison (and the pass / status it decides), after checking that every other field reproduces
exactly (rescore_file). Run from prototypes/fullstage:
  python -m dk6as6.adaa_validate --lib adaa-screen.so --rescore dk6as6/adaa_results.json [--workers N]
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import product
import json
from pathlib import Path
import warnings

import numpy as np

from dk6as6 import adaa, validate as V
from dk6as6.adaa_measure import CONFIGS, config, render
from dk6as6.stage import ExperimentalWarning


def compare(lib, name, nodes, model, mode, bias, reference_dir=None):
    reference = Path(V.ref_file(model, bias, mode))
    if reference_dir is not None:
        extra = Path(reference_dir) / reference.name
        if extra.is_file():
            reference = extra
    order, os = config(name)
    hardness = V.HARDNESS[model]
    fs = V.FS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ExperimentalWarning)
        kw = dict(bias=bias, quality=(os, None), mode=mode)
        st = (adaa.Stage(fs, adaa=order, nodes=nodes, grid_hardness=hardness, experimental=True, **kw)
              if order else V.stage(model, **kw))

    def simulate(x):
        out, stats, vgk, vg2k = render(lib, fs, os, order, nodes, mode, bias, x,
                                       hardness=hardness, voltages=True)
        capped = V.exp_capped(st, dict(vgk=vgk, vg2k=vg2k))
        return out, stats, vgk, capped

    sine, failures = {}, 0
    n = round(0.5 * fs)  # dk6as6.validate.sines default
    time = np.arange(n + st.latency_samples) / fs
    for a in V.AMPS:
        out, stat, _, capped = simulate(float(a) * np.sin(2 * np.pi * 1000 * time))
        assert stat["latency"] == st.latency_samples
        h = V.harmonics(out[stat["latency"]:], fs, 1000.0, 100)
        sine[a] = dict(H_peak_V=h[:5].tolist(), H_dBc=V.db_rel(h)[:5].tolist(),
                       thd_pct=float(100 * V.thd(h)))
        if capped:
            sine[a]["spice_exp_capped"] = True
        failures += stat["nonconverged"]

    result = dict(config=name, model=model, mode=mode, bias=bias, supported=st.supported,
                  thd_pct={a: s["thd_pct"] for a, s in sine.items()})
    if not reference.is_file():
        return dict(result, status="no_reference")
    ref = json.loads(reference.read_text())
    op = V.op_record(st)
    op_rel = float(max(abs(op[k] / ref["op"][k] - 1) for k in V.OP_KEYS))
    f, db = np.asarray(ref["ac"]["f"]), np.asarray(ref["ac"]["db"])
    lo, hi = V.CRIT["ac_band"]
    keep = (f >= lo) & (f <= hi)
    f, db = f[keep], db[keep]
    stage_db, chain_db = (V.small_signal(st, f) if not order else
                          (20 * np.log10(abs(st.response(f))),
                           20 * np.log10(abs(st.response(f) * st.rs.chain_response(f)))))
    ac_stage = float(np.max(abs(stage_db - db)))
    ac_chain = float(np.max(abs(chain_db - db)))
    harmonics = V.harm_dev(sine, ref)
    harm_err = [abs(h["dev_db"]) for row in harmonics.values() for h in row.values()
                if isinstance(h, dict) and h["tested"]]
    harm_uncompared = any(row.get("spice_exp_capped") and any(
        isinstance(h, dict) and h["ref_dBc"] > V.CRIT["harm_floor_dbc"] for h in row.values())
        for row in harmonics.values())

    nb = round(0.12 * fs)
    t = np.arange(nb + st.latency_samples) / fs
    x = 4 * np.sin(2 * np.pi * 1000 * t) * ((t > 0.01) & (t < 0.03))
    _, stat, vgk, capped = simulate(x)
    ti = (np.arange(len(vgk)) - stat["up_delay"] - order / 2) / (fs * os)
    keep = (ti >= 0) & (ti < nb / fs)
    burst = V.burst_compare(V.burst_metrics(ti[keep], vgk[keep]), ref["burst"])
    failures += stat["nonconverged"]
    harm_max = max(harm_err, default=0.0)
    passed = dict(op=op_rel < V.CRIT["op_rel"], ac_stage=ac_stage < V.CRIT["ac_db"],
                  ac_chain=ac_chain < V.CRIT["ac_db"],
                  harmonics=False if harm_max >= V.CRIT["harm_db"] else None if harm_uncompared else True,
                  burst=None if capped else bool(V.burst_ok(burst)), newton=failures == 0)
    return dict(result, reference=reference.name, status=V.status(dict(passed=passed)), passed=passed,
                op_rel=op_rel, ac_stage_db=ac_stage, ac_chain_db=ac_chain, harm_db=harm_max,
                thd_ref_pct={a: r["thd_ref_pct"] for a, r in harmonics.items()},
                max_h1_db=max(abs(r["H1_dev_db"]) for r in harmonics.values() if not r.get("spice_exp_capped")),
                burst={k: (float(burst[k]) if burst[k] is not None and np.isfinite(burst[k]) else None)
                       for k in ("min_rel", "traj_rel", "tau_rel", "straddle_min_rel")},
                nonconverged=failures)


RESCORED = ("burst", "passed", "status")    # the only fields rescore_file may change, and only through the burst


def reproduces(old, new):
    """#167: is the re-rendered row `new` the committed row `old`? Exactly equal: every field outside RESCORED, every
    pass flag but the burst's, the burst's traj_rel and tau_rel, and its straddle_min_rel (the pre-#167 shift,
    analysis.straddle_shift) to the committed one (its min_rel, for a row not yet rescored)."""
    ob, nb = old["burst"], new["burst"]
    return (set(new) == set(old) and all(new[k] == old[k] for k in old if k not in RESCORED)
            and {k: v for k, v in new["passed"].items() if k != "burst"}
            == {k: v for k, v in old["passed"].items() if k != "burst"}
            and nb["straddle_min_rel"] == ob.get("straddle_min_rel", ob["min_rel"])
            and nb["traj_rel"] == ob["traj_rel"] and nb["tau_rel"] == ob["tau_rel"])


def rescored(old, new):
    """The committed row `old` with the burst comparison of its reproduced re-render `new`: the burst, its pass flag,
    and the status (where the row has one) derived from the committed flags and that one."""
    passed = dict(old["passed"], burst=new["passed"]["burst"])
    row = dict(old, burst=new["burst"], passed=passed)
    if "status" in old:
        row["status"] = V.status(dict(passed=passed))
    return row


def rescore_file(path, recompute, workers=1):
    """#167: recompute(row) every validation row of committed record `path` that holds a burst comparison, and rewrite
    it as rescored() gives (the rest of the file is left as it is, byte for byte). Every recomputed row must reproduce
    the committed one (reproduces()), else ValueError and nothing is written. Rescoring a rescored file again changes
    nothing. Returns [(row, min_rel before, after, burst passed before, after)]."""
    path = Path(path)
    text = path.read_text()
    rows = [r for r in json.loads(text)["validation"] if "burst" in r]
    if workers > 1:
        with ProcessPoolExecutor(workers) as ex:
            fresh = list(ex.map(recompute, rows, chunksize=1))
    else:
        fresh = [recompute(r) for r in rows]
    out = []
    for old, new in zip(rows, fresh):
        if not reproduces(old, new):
            raise ValueError(f"{path.name}: {old['config']} {old.get('model', '')} {old['mode']} {old['bias']} "
                             f"does not reproduce ({old} vs {new})")
        line = json.dumps(old)
        if text.count(line) != 1:
            raise ValueError(f"{path.name}: row not found once as written: {line[:120]}")
        text = text.replace(line, json.dumps(rescored(old, new)))
        out.append((f"{old['config']} {old.get('model', old.get('fs'))} {old['mode']} {old['bias']}",
                    old["burst"]["min_rel"], new["burst"]["min_rel"], old["passed"]["burst"], new["passed"]["burst"]))
    path.write_text(text)
    return out


def _recompute(lib, nodes, row):
    """The row re-rendered at the first quadrature node count in `nodes` that reproduces it (else the last tried). The
    rows do not record their node count: adaa_results.json holds the ADAA configurations at 4 nodes and again at 2."""
    order, _ = config(row["config"])
    for n in nodes[:1] if not order else nodes:
        new = compare(lib, row["config"], n, row["model"], row["mode"], row["bias"])
        if reproduces(row, new):
            break
    return new


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--lib", required=True)
    p.add_argument("--out", type=Path)
    p.add_argument("--reference-dir", type=Path)
    p.add_argument("--configs", nargs="+", choices=CONFIGS, default=CONFIGS)
    p.add_argument("--nodes", type=int, choices=(2, 4, 8), default=4)
    p.add_argument("--models", nargs="+", choices=("dual", "dualg"), default=("dual", "dualg"))
    p.add_argument("--rescore", type=Path,
                   help="#167: rescore this committed record's burst comparisons (rescore_file)")
    p.add_argument("--workers", type=int, default=1, help="processes for --rescore")
    args = p.parse_args()
    if args.rescore:
        nodes = (args.nodes,) + tuple(n for n in (4, 2, 8) if n != args.nodes)
        rep = rescore_file(args.rescore, partial(_recompute, str(Path(args.lib).resolve()), nodes), args.workers)
        print(json.dumps(rep, indent=1))
        return
    if args.out is None:
        p.error("--out is required (unless --rescore)")

    biases = (0.1, 0.25, 0.45, 0.6)
    cases = [*product(("P1", "T", "P2"), biases), ("T", 0.35), ("T", 0.5)]
    with args.out.open("w") as out:
        for name, model, (mode, bias) in product(args.configs, args.models, cases):
            row = compare(args.lib, name, args.nodes, model, mode, bias, args.reference_dir)
            out.write(json.dumps(row, allow_nan=False) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
