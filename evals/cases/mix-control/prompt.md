Add a dry / wet mix to the mono 12AX7 stage, `dkcore::Stage` in `prototypes/fullstage/cpp/dk_core.h`:
`void set_mix(double wet)`, 0 = dry only, 1 = wet only (the default, output unchanged bit for bit). Dry is the input as
it came in, delayed by `latency_samples()` so that it lines up with the wet signal; wet is today's output including the
Output gain. Like the other gains, any thread may set it and it is read once per block. Blocks can have any length, and
both the float and the double `process()` need it. Leave `StereoStage` alone. Add a test to `cpp/test_core.cpp`.
