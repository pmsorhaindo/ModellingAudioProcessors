# #103 Investigate filter for v1

v1 includes the post-distortion low-pass filter (decision recorded on #75). This issue goes from research to a C++ port.

**Steps**
- [ ] Research: type, plausible topologies, and how the source and load impedances interact with the 6AS6 plate. Pick
      one revision's corners as the v1 target (coordinate with #102).
- [ ] Pick the modelling method on purpose and write down why.
- [ ] Python prototype next to `dk6as6/`.
- [ ] Validation: an ngspice reference of the chosen topology, magnitude/phase error limits, behaviour at drive, and a
      check against any digitised manual curve.
- [ ] C++ port in the core (no allocation, locks or syscalls on the audio thread; denormal-safe), with tests and a
      benchmark.
