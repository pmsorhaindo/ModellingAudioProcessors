`prototypes/fullstage/spice6as6/run_refs.py` simulates each case with two ngspice calls, `main` and `burst`, one after
the other. They are independent and each takes minutes. Make `run()` start both at once so a case takes as long as the
slower one. Keep the function's signature, the output files and the error message it raises when ngspice fails.

ngspice is not installed here. The `NGSPICE` environment variable names the binary, so a small stand-in script is enough
to try it. Add a test to `spice6as6/tests/`.
