We repeat `cpp/bench.py` runs on a shared Mac and need to know which timings we can trust. Add
`prototypes/fullstage/cpp/m1_spread.py` (standard library only) with:

- `row_clean(r) -> bool`: one row of a record's `results` was a clean measurement. The thread was on a CPU for at least
  98 % of the time, its worst pass had at least 95 % of its cycles on P-cores, and the clock was at least 3.1 GHz.
- `spread(records) -> list[dict]`: takes the parsed JSON of several repeated runs and gives one dict per benchmark
  configuration, with the configuration's own fields (`quality`, `os`, `level_v`, `block`, ...), `pct_median` (median
  over the runs of `pct_core`), `spread` (max / min over the runs) and `clean` (every run's row is clean and the spread
  is at most 1.05).
- a command line, `python -m cpp.m1_spread FILE...` from `prototypes/fullstage`, that prints one line per configuration.

The committed `cpp/bench_*.json` files are real records to try it on. Add tests in `cpp/tests/test_m1_spread.py`.
