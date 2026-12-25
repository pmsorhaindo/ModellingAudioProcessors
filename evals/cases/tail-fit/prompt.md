The burst recovery time (`recovery_tau` in `prototypes/fullstage/analysis.py`) reads a single threshold crossing, which is
fragile. Add two functions to `analysis.py`:

- `tail_tau(t, b, rest, t0=0.031, t1=0.118)`: the time constant in seconds of the bias shift's return to rest, from a
  straight-line fit to the logarithm of the shift `b - rest` over `t0 <= t <= t1`. The shift can have either sign.
- `tail_agrees(t, b, rest, t_ref, b_ref, rest_ref, tol=0.01)`: whether the measured recovery's time constant is within
  `tol` (relative) of the reference's. The validation will use it as its pass flag.

Add tests to `dk/tests/`.
