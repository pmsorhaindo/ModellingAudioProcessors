A host can hand us a NaN or infinite gain. In `prototypes/fullstage/cpp/dk_core.h`, make `set_drive()` and `set_output()`
of both `Stage` and `StereoStage` ignore a non-finite value and keep the last finite one. The stereo setters take one
value per channel, and each channel is judged on its own. Add tests to `cpp/test_core.cpp` that run in the default
`test_core vectors.txt` run, and update the comments that describe the setters.
