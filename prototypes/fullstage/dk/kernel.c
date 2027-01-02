/* The per-sample loops of dk/stage.py and dk6as6/stage.py in C, for dk/kernel.py: a transcription, not a definition.
 *
 * The Python code defines the model. This file repeats dk/stage.py + dk/solver.py + dk/triode.py (libm) and
 * dk6as6/stage.py + dk6as6/solver.py + dk6as6/pentode.py operation for operation, in the same order, so that every
 * output, state and counter is bit-identical (dk/tests/test_kernel.py; kernel.py checks it again at run time and uses
 * the Python loop on any difference). A change to those Python files needs the same change here.
 *   - Compiled with -ffp-contract=off -fno-builtin-pow: no fused multiply-adds, and pow(x, 2.0) stays a pow call.
 *   - Matrix products go through the BLAS routine numpy's `@` calls (a pointer from kernel.py): its rounding depends
 *     on the library, and a loop written here would not reproduce it.
 *   - Where Python would raise (OverflowError, ZeroDivisionError) outside solver._resid3_safe, or a value is not
 *     finite, a run returns 1; the caller then discards it and runs the block in Python, which decides what happens.
 *   - PMAX(a, b) is Python's max(a, b), NaN included.
 *   - Each run starts with the floating-point exception flags clear, and kernel_fpe() reports which it raised: kernel.py
 *     gives the block to Python when numpy's error state does not ignore one of them (np.errstate), since the numpy
 *     operations of the Python loop, a subset of these, could then warn, raise or call. */
#include <fenv.h>
#include <math.h>
#include <stdint.h>
#include <string.h>

/* The flags are observed: no trapping operation may be evaluated speculatively (clang would otherwise compute both
 * sides of `sk > 0.0 ? pk / sk : 0.0` and raise 0/0's invalid flag). GCC does not speculate them (-ftrapping-math). */
#ifdef __clang__
#pragma STDC FENV_ACCESS ON
#endif

typedef void (*Gemv64)(int, int, int64_t, int64_t, double, const double *, int64_t, const double *, int64_t, double,
                       double *, int64_t);
typedef void (*Gemv32)(int, int, int32_t, int32_t, double, const double *, int32_t, const double *, int32_t, double,
                       double *, int32_t);
static void *GEMV;                             /* cblas_dgemv, and whether its integers are 64-bit */
static int GEMV_ILP64;
static int SUM_COMPENSATED;                    /* Python >= 3.12: sum() of floats is Neumaier's */

void kernel_init(void *gemv, int ilp64, int sum_compensated) {
    GEMV = gemv; GEMV_ILP64 = ilp64; SUM_COMPENSATED = sum_compensated;
}
/* The exception flags raised since the last run started: 1 divide, 2 over, 4 under, 8 invalid (numpy's names) */
int kernel_fpe(void) {
    const int f = fetestexcept(FE_ALL_EXCEPT);
    return (f & FE_DIVBYZERO ? 1 : 0) | (f & FE_OVERFLOW ? 2 : 0) | (f & FE_UNDERFLOW ? 4 : 0) | (f & FE_INVALID ? 8 : 0);
}
/* y = M x, M r x c in C order: numpy's own call for it (column major, transposed) */
void kernel_gemv(const double *M, int r, int c, const double *x, double *y) {
    if (GEMV_ILP64) ((Gemv64)GEMV)(102, 112, c, r, 1.0, M, c, x, 1, 0.0, y, 1);
    else ((Gemv32)GEMV)(102, 112, c, r, 1.0, M, c, x, 1, 0.0, y, 1);
}
#define mv kernel_gemv

#define PMAX(a, b) ((b) > (a) ? (b) : (a))
#define PI 3.141592653589793
enum { MAX_DIM = 16 };                         /* states or outputs; kernel.py checks it */

static inline double softplus(double x) { return (x > 0.0 ? x : 0.0) + log1p(exp(-fabs(x))); }

static inline double sigmoid(double x) {
    if (x >= 0.0) return 1.0 / (1.0 + exp(-x));
    const double e = exp(x);
    return e / (1.0 + e);
}

/* softplus and sigmoid from one shared exp(-|x|) */
static inline void softplus_sigmoid(double x, double *sp, double *sg) {
    const double e = exp(-fabs(x));
    if (x >= 0.0) { *sp = x + log1p(e); *sg = 1.0 / (1.0 + e); }
    else { *sp = log1p(e); *sg = e / (1.0 + e); }
}

/* float ** float; *err where Python raises or returns a complex number */
static inline double ppow(double a, double b, int *err) {
    const double r = pow(a, b);
    if (!isfinite(r) && isfinite(a) && isfinite(b)) *err = 1;
    return r;
}

/* sum() of four floats as this Python computes it */
static double psum4(double a, double b, double c, double d) {
    if (!SUM_COMPENSATED) return a + b + c + d;
    const double rest[3] = {b, c, d};
    double hi = a, lo = 0.0;
    for (int k = 0; k < 3; k++) {
        const double x = rest[k], t = hi + x;
        if (fabs(hi) >= fabs(x)) lo += (hi - t) + x;
        else lo += (x - t) + hi;
        hi = t;
    }
    return (lo != 0.0 && isfinite(lo)) ? hi + lo : hi;
}

/* ---- the 12AX7 stage: dk/triode.py, dk/solver.py, dk/stage.py ---------------------------------------------------- */
typedef struct { double G, mu, gamma, C, Gg, xi, Cg, Ig0; } Triode;

/* triode.currents: J = d(Ig, Ia)/d(Vgk, Vak), row by row */
static inline void currents(const Triode *p, double vgk, double vak, double *ig, double *ia, double J[4], int *err) {
    double sp, sigk, sigg;
    softplus_sigmoid(p->C * (vak / p->mu + vgk), &sp, &sigk);
    const double sk = sp / p->C, pk = ppow(sk, p->gamma, err), ik = p->G * pk;
    const double dik_dz = p->G * p->gamma * (sk > 0.0 ? pk / sk : 0.0) * sigk;
    softplus_sigmoid(p->Cg * vgk, &sp, &sigg);
    const double sg = sp / p->Cg, pg = ppow(sg, p->xi, err);
    *ig = p->Gg * pg + p->Ig0;
    const double dig = p->Gg * p->xi * (sg > 0.0 ? pg / sg : 0.0) * sigg;
    *ia = ik - *ig;
    J[0] = dig; J[1] = 0.0; J[2] = dik_dz - dig; J[3] = dik_dz / p->mu;
}

static inline void currents_only(const Triode *p, double vgk, double vak, double *ig, double *ia, int *err) {
    const double ik = p->G * ppow(softplus(p->C * (vak / p->mu + vgk)) / p->C, p->gamma, err);
    *ig = p->Gg * ppow(softplus(p->Cg * vgk) / p->Cg, p->xi, err) + p->Ig0;
    *ia = ik - *ig;
}

static double pnjlim(double vnew, double vold, double vt, double vcrit) {
    if (vnew > vcrit && fabs(vnew - vold) > 2.0 * vt) {
        if (vold > 0.0) {
            const double arg = 1.0 + (vnew - vold) / vt;
            return arg > 0.0 ? vold + vt * log(arg) : vcrit;
        }
        return vnew > vt ? vt * log(vnew / vt) : vnew;
    }
    return vnew;
}

typedef struct { double vt, vcrit, tol_v, tol_f; int max_it, ls_max; } Newton;       /* dk/solver.py's constants */

static inline void resid(const double p[2], const double K[4], double v0, double v1, double ig, double ia,
                         double f[2]) {
    f[0] = p[0] - K[0] * ig - K[1] * ia - v0;
    f[1] = p[1] - K[2] * ig - K[3] * ia - v1;
}

/* solver.solve: s = (Vgk, Vak, Ig, Ia), the start's voltages in. Returns the iterations; *ok = converged. */
static int solve(const double p[2], const double K[4], double s[4], const Triode *t, const Newton *nw, int *ok,
                 int *err) {
    double v0 = s[0], v1 = s[1], ig, ia, J[4], f[2];
    currents(t, v0, v1, &ig, &ia, J, err);
    resid(p, K, v0, v1, ig, ia, f);
    double fb = PMAX(fabs(f[0]), fabs(f[1])), best[4] = {v0, v1, ig, ia};
    for (int it = 1; it <= nw->max_it; it++) {
        const double a = -(K[0] * J[0] + K[1] * J[2]) - 1.0, b = -(K[0] * J[1] + K[1] * J[3]);
        const double c = -(K[2] * J[0] + K[3] * J[2]), d = -(K[2] * J[1] + K[3] * J[3]) - 1.0;
        const double det = a * d - b * c;
        if (det == 0.0) *err = 1;
        const double d0 = -(d * f[0] - b * f[1]) / det, d1 = -(-c * f[0] + a * f[1]) / det;
        const double n0 = pnjlim(v0 + d0, v0, nw->vt, nw->vcrit);
        const double s0 = n0 - v0, s1 = d1 * (d0 != 0.0 ? (n0 - v0) / d0 : 1.0);
        const double fn = PMAX(fabs(f[0]), fabs(f[1]));
        double lam = 1.0, g[2], gig, gia, gJ[4];
        currents(t, v0 + s0, v1 + s1, &gig, &gia, gJ, err);
        resid(p, K, v0 + s0, v1 + s1, gig, gia, g);
        if (!(PMAX(fabs(g[0]), fabs(g[1])) < fn || fn < nw->tol_f)) {
            for (int h = 0; h < nw->ls_max - 1; h++) {
                lam *= 0.5;
                currents_only(t, v0 + lam * s0, v1 + lam * s1, &gig, &gia, err);
                resid(p, K, v0 + lam * s0, v1 + lam * s1, gig, gia, g);
                if (PMAX(fabs(g[0]), fabs(g[1])) < fn) break;
            }
            double unused_ig, unused_ia;
            currents(t, v0 + lam * s0, v1 + lam * s1, &unused_ig, &unused_ia, gJ, err);
        }
        if (*err) return 0;
        const double dv = PMAX(fabs(lam * s0), fabs(lam * s1));
        v0 = v0 + lam * s0; v1 = v1 + lam * s1;
        f[0] = g[0]; f[1] = g[1]; ig = gig; ia = gia;
        memcpy(J, gJ, sizeof J);
        const double fa = PMAX(fabs(f[0]), fabs(f[1]));
        const double now[4] = {v0, v1, ig, ia};
        if (dv < nw->tol_v && fa < nw->tol_f) { memcpy(s, now, sizeof now); *ok = 1; return it; }
        if ((fa < fb || !(fb < INFINITY)) && fabs(f[0]) + fabs(f[1]) < INFINITY) {
            fb = fa;
            memcpy(best, now, sizeof now);
        }
    }
    memcpy(s, best, sizeof best);
    *ok = 0;
    return nw->max_it;
}

/* The discretised circuit, shared by both stages: circuit.build's matrices in C order, the vin columns of B, E and H,
 * and the operating-point constants (Stage._rest / Stage.reset). */
typedef struct {
    int nx, ny, np, ni;                        /* states, outputs, valve voltages (p), valve currents */
    const double *A, *C, *D, *F, *G, *K, *B0, *E0, *H0, *p_dc, *y_dc, *i_dc;
} Circuit;

static inline void port_voltages(const Circuit *m, const double *x, double s, double *p) {
    double gx[MAX_DIM];
    mv(m->G, m->np, m->nx, x, gx);
    for (int k = 0; k < m->np; k++) p[k] = gx[k] + m->H0[k] * s + m->p_dc[k];
}

/* The recorded node voltages (rows idx[0 .. nrec-1] of the outputs) of sample n of N, then the state update. Every
 * output row is formed, as numpy's vector sum in the Python loop forms them, so that an unrecorded row raises its
 * floating-point exceptions too (kernel_fpe); idx is run-time data, so none of them can be left out. */
static inline void output_and_update(const Circuit *m, double *x, double s, const double *inl, int nrec, const int *idx,
                                     double *rec, int64_t N, int64_t n) {
    double a[MAX_DIM], b[MAX_DIM];
    if (nrec) {
        mv(m->D, m->ny, m->nx, x, a);
        mv(m->F, m->ny, m->ni, inl, b);
        double y[MAX_DIM];
        for (int k = 0; k < m->ny; k++) y[k] = a[k] + m->E0[k] * s + b[k] + m->y_dc[k];
        for (int j = 0; j < nrec; j++) rec[j * N + n] = y[idx[j]];
    }
    mv(m->A, m->nx, m->nx, x, a);
    mv(m->C, m->nx, m->ni, inl, b);
    for (int k = 0; k < m->nx; k++) x[k] = a[k] + m->B0[k] * s + b[k];
}

/* dk/stage.Stage.process_internal's loop. x, v and q (Stage.x, v, v_prev) are updated in place; vgk may be NULL. */
int kernel_run_12ax7(int64_t N, const double *vin, const Circuit *m, const Triode *t, const Newton *nw, double *x,
                     double *v, double *q, int nrec, const int *idx, double *rec, double *vgk, int16_t *iters,
                     int64_t *bad) {
    feclearexcept(FE_ALL_EXCEPT);
    *bad = 0;
    for (int64_t n = 0; n < N; n++) {
        const double s = vin[n];
        double p[2], sol[4] = {2.0 * v[0] - q[0], 2.0 * v[1] - q[1], 0.0, 0.0};
        int ok = 0, err = 0;
        port_voltages(m, x, s, p);
        q[0] = v[0]; q[1] = v[1];
        iters[n] = (int16_t)solve(p, m->K, sol, t, nw, &ok, &err);
        if (err || !isfinite(sol[0] + sol[1] + sol[2] + sol[3])) return 1;
        v[0] = sol[0]; v[1] = sol[1];
        *bad += !ok;
        const double inl[2] = {sol[2] - m->i_dc[0], sol[3] - m->i_dc[1]};
        if (vgk) vgk[n] = v[0];
        output_and_update(m, x, s, inl, nrec, idx, rec, N, n);
    }
    return 0;
}

/* ---- the 6AS6 stage: dk6as6/pentode.py, dk6as6/solver.py, dk6as6/stage.py ---------------------------------------- */
typedef struct {
    double MU, EX, KG1, KP, FMAX, MU3, V3C, S3, P3, RI, KVB, KR, XA;               /* the valve parameter set */
    double VA0, VG2_FLOOR, VA_FLOOR;                                               /* pentode.py's constants */
    double GG, XI, CG;                                                             /* pentode.grid() */
} Pentode;

/* pentode.cathode_share. Returns 1 where Python raises, as the two laws below. */
static int cathode_share(const Pentode *q, const double v[4], double *ik, double dik[4], double *f, double dfs[4]) {
    const double vg1 = v[0], vg2 = v[1], vg3 = v[2], va = v[3], S3 = q->S3, RI = q->RI;
    int err = 0;
    const int floored = vg2 <= q->VG2_FLOOR;
    const double g2 = floored ? q->VG2_FLOOR : vg2;
    const double a = q->KP * (1.0 / q->MU + vg1 / g2), spa = softplus(a), sa = sigmoid(a);
    const double e1 = g2 / q->KP * spa;
    const double de1_g2 = floored ? 0.0 : spa / q->KP - sa * vg1 / g2;
    const double ik0 = 2.0 * ppow(e1, q->EX, &err) / q->KG1;
    const double dik0 = 2.0 * q->EX * ppow(e1, q->EX - 1.0, &err) / q->KG1;
    const double dik0_g1 = dik0 * sa, dik0_g2 = dik0 * de1_g2;
    double up, dup;
    if (q->XA == 1.0) {
        up = va > 0.0 ? va / q->MU3 : 0.0;
        dup = va > 0.0 ? 1.0 / q->MU3 : 0.0;
    } else {
        const double x = (va > q->VA_FLOOR ? va : q->VA_FLOOR) / q->VA0, xa = ppow(x, q->XA, &err);
        up = q->VA0 / q->MU3 * (1.0 + (xa - 1.0) / q->XA);
        dup = va > q->VA_FLOOR ? xa / x / q->MU3 : 0.0;
    }
    const double z = (vg3 + up - q->V3C - RI * ik0) / S3;
    const double dz[4] = {-RI * dik0_g1 / S3, -RI * dik0_g2 / S3, 1.0 / S3, dup / S3};
    const double s = exp(-q->P3 * softplus(-z)), sm = sigmoid(-z), ds = s * q->P3 * sm;
    const double knee = va > 0.0 ? 2.0 / PI * atan(va / q->KVB) : 0.0;
    const double dknee = va > 0.0 ? 2.0 / PI / q->KVB / (1.0 + ppow(va / q->KVB, 2.0, &err)) : 0.0;
    *f = q->FMAX * knee * s;
    const double df_z = q->FMAX * knee * ds, df_a = q->FMAX * dknee * s;
    const double kf = 1.0 - q->KR * sm;
    *ik = ik0 * kf;
    const double dik_z = ik0 * q->KR * sm * (1.0 - sm);
    dik[0] = dik0_g1 * kf + dik_z * dz[0];
    dik[1] = dik0_g2 * kf + dik_z * dz[1];
    dik[2] = dik_z * dz[2];
    dik[3] = dik_z * dz[3];
    for (int j = 0; j < 3; j++) dfs[j] = df_z * dz[j];
    dfs[3] = df_z * dz[3] + df_a;
    return err;
}

/* pentode.currents: i = (Ip, Ig2), J its 2x4 Jacobian */
static int law2(const Pentode *q, const double v[4], double i[2], double J[8]) {
    double ik, f, dik[4], dfs[4];
    const int err = cathode_share(q, v, &ik, dik, &f, dfs);
    i[0] = ik * f;
    i[1] = ik - i[0];
    for (int j = 0; j < 4; j++) { J[j] = dik[j] * f + ik * dfs[j]; J[4 + j] = dik[j] - J[j]; }
    return err;
}

/* pentode.currents_grid: i = (Ip, Ig2, Ig1); J = the first two rows of the Jacobian, then dIg1/dVg1k (the rest is 0) */
static int law3(const Pentode *q, const double v[4], double i[3], double J[9]) {
    double ik, f, dik[4], dfs[4], sp, sg, ig1 = 0.0, dig1 = 0.0;
    int err = cathode_share(q, v, &ik, dik, &f, dfs);
    softplus_sigmoid(q->CG * v[0], &sp, &sg);
    const double s = sp / q->CG;
    if (!(s <= 0.0)) {
        const double pg = ppow(s, q->XI, &err);
        ig1 = q->GG * pg;
        dig1 = q->GG * q->XI * pg / s * sg;
    }
    const double ipk = ik - ig1;
    dik[0] = dik[0] - dig1;
    i[0] = ipk * f;
    i[1] = ipk - i[0];
    i[2] = ig1;
    for (int j = 0; j < 4; j++) { J[j] = dik[j] * f + ipk * dfs[j]; J[4 + j] = dik[j] - J[j]; }
    J[8] = dig1;
    return err;
}

static inline double max4(const double x[4]) {
    double m = x[0];
    for (int k = 1; k < 4; k++) m = PMAX(m, x[k]);
    return m;
}

/* solver._resid: K is 4x2 */
static int resid2(const double p[4], const double *K, double i0, double i1, const Pentode *q, double r[2], double *fv,
                  double v[4], double J[8]) {
    double i[2], kr[4];
    for (int k = 0; k < 4; k++) v[k] = p[k] - K[2 * k] * i0 - K[2 * k + 1] * i1;
    const int err = law2(q, v, i, J);
    r[0] = i0 - i[0];
    r[1] = i1 - i[1];
    for (int k = 0; k < 4; k++) kr[k] = fabs(K[2 * k] * r[0] + K[2 * k + 1] * r[1]);
    *fv = max4(kr);
    return err;
}

/* solver.solve: i = the start in, the currents out. Returns the iterations; *ok = converged. */
static int solve2(const double p[4], const double *K, double i[2], double v[4], const Pentode *q, const Newton *nw,
                  int *ok, int *err) {
    double i0 = i[0], i1 = i[1], r[2], fv, J[8];
    *err = resid2(p, K, i0, i1, q, r, &fv, v, J);
    double fb = fv, best_v[4], best_i[2] = {i0 - r[0], i1 - r[1]};
    memcpy(best_v, v, sizeof best_v);
    for (int it = 1; it <= nw->max_it && !*err; it++) {
        const double a = 1.0 + psum4(J[0] * K[0], J[1] * K[2], J[2] * K[4], J[3] * K[6]);
        const double b = psum4(J[0] * K[1], J[1] * K[3], J[2] * K[5], J[3] * K[7]);
        const double c = psum4(J[4] * K[0], J[5] * K[2], J[6] * K[4], J[7] * K[6]);
        const double d = 1.0 + psum4(J[4] * K[1], J[5] * K[3], J[6] * K[5], J[7] * K[7]);
        const double det = a * d - b * c;
        if (det == 0.0) { *err = 1; break; }
        const double s0 = -(d * r[0] - b * r[1]) / det, s1 = -(-c * r[0] + a * r[1]) / det;
        double lam = 1.0, g[2], gv, gvolt[4], gJ[8], step[4];
        *err |= resid2(p, K, i0 + s0, i1 + s1, q, g, &gv, gvolt, gJ);
        if (!(gv < fv || fv < nw->tol_f)) {
            for (int h = 0; h < nw->ls_max - 1 && !*err; h++) {
                lam *= 0.5;
                *err |= resid2(p, K, i0 + lam * s0, i1 + lam * s1, q, g, &gv, gvolt, gJ);
                if (gv < fv) break;
            }
        }
        for (int k = 0; k < 4; k++) step[k] = fabs(K[2 * k] * lam * s0 + K[2 * k + 1] * lam * s1);
        const double dv = max4(step);
        i0 = i0 + lam * s0; i1 = i1 + lam * s1;
        r[0] = g[0]; r[1] = g[1]; fv = gv;
        memcpy(v, gvolt, sizeof gvolt);
        memcpy(J, gJ, sizeof J);
        if (dv < nw->tol_v && fv < nw->tol_f) { i[0] = i0 - r[0]; i[1] = i1 - r[1]; *ok = 1; return it; }
        if ((fv < fb || !(fb < INFINITY)) && fabs(r[0]) + fabs(r[1]) < INFINITY) {
            fb = fv;
            memcpy(best_v, v, sizeof best_v);
            best_i[0] = i0 - r[0]; best_i[1] = i1 - r[1];
        }
    }
    memcpy(v, best_v, sizeof best_v);
    memcpy(i, best_i, sizeof best_i);
    *ok = 0;
    return nw->max_it;
}

static inline double k_dot3(const double *K, int row, const double x[3]) {
    return K[3 * row] * x[0] + K[3 * row + 1] * x[1] + K[3 * row + 2] * x[2];
}

static inline void volts3(const double p[4], const double *K, const double i[3], double v[4]) {
    for (int k = 0; k < 4; k++) v[k] = p[k] - K[3 * k] * i[0] - K[3 * k + 1] * i[1] - K[3 * k + 2] * i[2];
}

/* solver._resid3_safe (K is 4x3): 0 and *fv = inf where it returns None */
static int resid3(const double p[4], const double *K, const double i[3], const Pentode *q, int jac, double r[3],
                  double *fv, double v[4], double J[9]) {
    double c[3], kr[4];
    volts3(p, K, i, v);
    *fv = INFINITY;
    if (law3(q, v, c, J)) return 0;
    for (int k = 0; k < 3; k++) r[k] = i[k] - c[k];
    for (int k = 0; k < 4; k++) kr[k] = fabs(k_dot3(K, k, r));
    const double m = max4(kr);
    if (!(m < INFINITY)) return 0;
    if (jac) for (int k = 0; k < 9; k++) if (!isfinite(J[k])) return 0;
    *fv = m;
    return 1;
}

/* solver._step3: 0 where Python's division by det raises */
static int step3(const double J[9], const double *K, const double r[3], double x[3]) {
    double m[2][3];
    for (int a = 0; a < 2; a++) {
        const double *j = J + 4 * a;
        for (int c = 0; c < 3; c++) {
            if (a == c) m[a][c] = 1.0 + j[0] * K[c] + j[1] * K[3 + c] + j[2] * K[6 + c] + j[3] * K[9 + c];
            else m[a][c] = j[0] * K[c] + j[1] * K[3 + c] + j[2] * K[6 + c] + j[3] * K[9 + c];
        }
    }
    const double m00 = m[0][0], m01 = m[0][1], m02 = m[0][2], m10 = m[1][0], m11 = m[1][1], m12 = m[1][2];
    const double m20 = J[8] * K[0], m21 = J[8] * K[1], m22 = 1.0 + J[8] * K[2], r0 = r[0], r1 = r[1], r2 = r[2];
    const double c0 = m11 * m22 - m12 * m21, c1 = m12 * m20 - m10 * m22, c2 = m10 * m21 - m11 * m20;
    const double det = m00 * c0 + m01 * c1 + m02 * c2;
    if (det == 0.0) return 0;
    x[0] = -((r0 * c0 + m01 * (r2 * m12 - r1 * m22) + m02 * (r1 * m21 - r2 * m11)) / det);
    x[1] = -((m00 * (r1 * m22 - r2 * m12) + r0 * c1 + m02 * (r2 * m10 - r1 * m20)) / det);
    x[2] = -((m00 * (r2 * m11 - r1 * m21) + m01 * (r1 * m20 - r2 * m10) + r0 * c2) / det);
    return 1;
}

/* solver.solve_grid: v and out = the currents at the returned iterate, *res its residual. Returns the iterations. */
static int solve_grid(const double p[4], const double *K, const double start[3], const Pentode *q, const Newton *nw,
                      double v[4], double out[3], int *ok, double *res) {
    double i[3], r[3], fv, J[9], best_v[4], best_i[3];
    int it = 0;
    *ok = 0;
    memcpy(i, start, sizeof i);
    if (!resid3(p, K, i, q, 1, r, &fv, v, J)) {
        memcpy(out, i, sizeof i);
        *res = INFINITY;
        return 0;
    }
    double fb = fv;
    memcpy(best_v, v, sizeof best_v);
    for (int k = 0; k < 3; k++) best_i[k] = i[k] - r[k];
    for (int n = 1; n <= nw->max_it; n++) {
        double s[3], t[3], gr[3], gv, gvolt[4], gJ[9], lam = 1.0, step[4];
        it = n;
        if (!step3(J, K, r, s) || !isfinite(s[0]) || !isfinite(s[1]) || !isfinite(s[2])) break;
        for (int k = 0; k < 3; k++) t[k] = i[k] + s[k];
        int finite = resid3(p, K, t, q, 1, gr, &gv, gvolt, gJ);
        if (!(gv < fv || fv < nw->tol_f)) {
            for (int h = 0; h < nw->ls_max - 1; h++) {
                lam *= 0.5;
                for (int k = 0; k < 3; k++) t[k] = i[k] + lam * s[k];
                finite = resid3(p, K, t, q, 0, gr, &gv, gvolt, gJ);
                if (gv < fv) break;
            }
            if (finite) finite = resid3(p, K, t, q, 1, gr, &gv, gvolt, gJ);
        }
        if (!finite) break;
        for (int k = 0; k < 4; k++) step[k] = fabs(lam * k_dot3(K, k, s));
        const double dv = max4(step);
        memcpy(i, t, sizeof i);
        memcpy(r, gr, sizeof r);
        memcpy(v, gvolt, sizeof gvolt);
        memcpy(J, gJ, sizeof J);
        fv = gv;
        if (dv < nw->tol_v && fv < nw->tol_f) {
            for (int k = 0; k < 3; k++) out[k] = i[k] - r[k];
            *ok = 1;
            *res = fv;
            return it;
        }
        if (fv < fb) {
            fb = fv;
            memcpy(best_v, v, sizeof best_v);
            for (int k = 0; k < 3; k++) best_i[k] = i[k] - r[k];
        }
    }
    memcpy(v, best_v, sizeof best_v);
    memcpy(out, best_i, sizeof best_i);
    *res = fb;
    return it;
}

/* solver.solve_grid_restarts: returns the iterations summed over the *attempts */
static int solve_grid_restarts(const double p[4], const double *K, const double *const starts[3], const Pentode *q,
                               const Newton *nw, double v[4], double i[3], int *ok, int *attempts) {
    double best = INFINITY;
    int total = 0;
    for (int k = 0; k < 3; k++) {
        double tv[4], ti[3], res;
        total += solve_grid(p, K, starts[k], q, nw, tv, ti, ok, &res);
        *attempts = k + 1;
        if (*ok || k == 0 || res < best) {
            best = res;
            memcpy(v, tv, sizeof tv);
            memcpy(i, ti, sizeof ti);
        }
        if (*ok) break;
    }
    return total;
}

/* dk6as6/stage.Stage.process_internal's loop. x, i and q (Stage.x, i, i_prev) are updated in place. sig: vgk, vg2k,
 * vak, ig1, ipk, each NULL if not recorded. count: not converged, out of the law, restarted. */
int kernel_run_6as6(int64_t N, const double *vin, const Circuit *m, const Pentode *t, const Newton *nw, double *x,
                    double *i, double *q, int nrec, const int *idx, double *rec, double *const *sig, int16_t *iters,
                    int64_t *count) {
    feclearexcept(FE_ALL_EXCEPT);
    const int ni = m->ni;
    count[0] = count[1] = count[2] = 0;
    for (int64_t n = 0; n < N; n++) {
        const double s = vin[n];
        double p[4], v[4], e[3] = {0.0, 0.0, 0.0}, inl[3];
        int ok = 0, err = 0, attempts = 1;
        port_voltages(m, x, s, p);
        for (int k = 0; k < ni; k++) { e[k] = 2.0 * i[k] - q[k]; q[k] = i[k]; }
        if (ni == 2) {
            iters[n] = (int16_t)solve2(p, m->K, e, v, t, nw, &ok, &err);
            i[0] = e[0]; i[1] = e[1];
        } else {
            const double *const starts[3] = {e, q, m->i_dc};
            iters[n] = (int16_t)solve_grid_restarts(p, m->K, starts, t, nw, v, i, &ok, &attempts);
        }
        if (err || !isfinite(i[0] + i[1] + v[0] + v[1] + v[2] + v[3])) return 1;
        count[0] += !ok;
        count[1] += (ni == 2 ? v[0] > 0.0 : i[0] + i[1] < 0.0) || v[3] < 0.0;
        count[2] += attempts > 1;
        for (int k = 0; k < ni; k++) inl[k] = i[k] - m->i_dc[k];
        if (sig[0]) sig[0][n] = v[0];
        if (sig[1]) sig[1][n] = v[1];
        if (sig[2]) sig[2][n] = v[3];
        if (sig[3]) sig[3][n] = ni == 3 ? i[2] : 0.0;
        if (sig[4]) sig[4][n] = i[0] + i[1];
        output_and_update(m, x, s, inl, nrec, idx, rec, N, n);
    }
    return 0;
}
