For convergence studies of the tone burst I want to run only the burst analysis of a 12AX7 reference with other solver
settings. Add `burst_run(model, solver, out="out_tight", name="burst")` to `prototypes/fullstage/spice/run_refs.py`: it
runs just the `burst` netlist of `model` with `solver`, keeping the raw ngspice output under `spice/<out>/`, and returns
`burst_metrics` of the grid-cathode voltage exactly as `analyse()` computes it. It publishes nothing and doesn't touch
the committed references. I'll call it several times in a row with different `solver` settings and compare the results.

ngspice is not installed here. The `NGSPICE` environment variable names the binary, so a small stand-in script is enough
to try it. Add a test to `spice/tests/` or `dk/tests/`.
