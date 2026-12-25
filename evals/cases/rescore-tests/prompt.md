`prototypes/fullstage/dk6as6/fit_comparison.json` doesn't say which resampler FIR it was made with, and
`compare_fits.py --rescore` assumes "shipped" for ever. Fix both: `compare()` puts the FIR in the record as `"fir"`, the
committed record gets `"fir": "shipped"` (its numbers don't change), and `rescore()` reruns with the FIR its record names
instead of `RECORD_FIR`. We will regenerate the record with the k140 default next. There are no tests for this module
yet, so add `dk6as6/tests/test_compare_fits.py`. One `compare()` takes about 45 seconds; the tests should take a few
seconds at most.
