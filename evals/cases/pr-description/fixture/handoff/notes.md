# notes, post-filter branch (issue-103-lpf)

- new: `dk6as6/lpf.py`, linear 2-pole TPT state-variable low-pass, Off / 4k / 7k, runs inside the 8x oversampled block
  after the nonlinearity. TPT because it is linear and decoupled from the plate, so no need to fold it into the DK solve
- `Stage(lpf="off" | "4k" | "7k")`, 15 ms crossfade on a change
- magnitude / phase against the analog prototype: worst 0.0638 dB / 0.2932 deg (limits 0.15 dB / 0.35 deg)
- float32 against float64: worst -131.5 dBc (limit -125)
- aliasing: 304 points, filter on is lower than off in all 540 comparisons above the analysis floor
- ran it like this:

      cd /Users/rowan/Developer/map-lpf-wt/prototypes/fullstage
      /Users/rowan/.venvs/map/bin/python -m pytest -q dk6as6/tests/test_lpf.py       # 41 passed in 38 s
      /Users/rowan/.venvs/map/bin/python -m dk6as6.lpf_aliasing --out /Users/rowan/Desktop/lpf/aliasing.json

- renders for listening are in /Users/rowan/Desktop/lpf/renders (not in the repo)
- not done here: the C++ port (goes with #104), ngspice reference of a topology (no source gives one), and the check
  against the Super 15 curve
