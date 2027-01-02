I want to know whether the C++ 6AS6 aliasing figures depend on how long we let the stage settle before the analysis
window. Add `--settle SECONDS` to the `sweep` and `scan` commands of `prototypes/fullstage/cpp/aliasing_6as6.py` (default:
the current `SETTLE_S`) and record the value that was used in the output's `method`. A full sweep takes a long time, so
don't run one.
