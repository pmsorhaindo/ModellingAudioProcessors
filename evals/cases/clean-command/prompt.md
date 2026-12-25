Killed `prototypes/fullstage/spice6as6/run_refs.py` runs leave staging directories, temporary pointer files and generated
netlists behind, and old run directories pile up when a run dies before it prunes. Add `--clean [DIR]` to the script to
remove these leftovers. `DIR` is the output directory, `out` by default (relative to `spice6as6/`, or absolute); the
generated `_gen_*.cir` netlists are next to the script. Print each path it removes. Someone may be running references in
another terminal while I clean. Add tests.
