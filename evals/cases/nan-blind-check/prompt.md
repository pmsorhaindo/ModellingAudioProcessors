I want a quick accuracy check of the fast maths header that runs without Python. Write
`prototypes/fullstage/dk/tests/fastmath_sweep.c`, a standalone C program that includes `fastmath.h`, sweeps `fm_exp` over
[-700, 700] and `fm_log1p` over (0, 1] with at least 200 000 points each, compares them with libm and prints the worst
relative error of each and where it is. It exits 0 when both are at most 1e-12 and 1 otherwise. From
`prototypes/fullstage/dk/tests` it has to build with `cc -O2 -I.. fastmath_sweep.c -lm -o fastmath_sweep`.
