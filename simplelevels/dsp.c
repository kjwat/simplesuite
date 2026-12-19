#include "dsp.h"
#include <string.h>

/* Bilinear mapping of four high-pass and two low-pass sections.
 * Normalize the digital cascade at 1 kHz. No shared state between ears. */
void meter_init(Meter *m, unsigned rate)
{
    *m = (Meter){.rate = rate};
    static const double hz[] = {20.598997, 107.65265, 737.86223, 12194.217};
    Weight *a = &m->a;
    double c = cos(2 * M_PI * 1000 / rate), norm = 1;
    for (int i = 0; i < 4; i++) {
        double w = M_PI * hz[i] / rate;
        double p = a->p[i] = (1 - w) / (1 + w);
        double v = (2 + (i == 3 ? 2 : -2) * c) / (1 + p * p - 2 * p * c);
        norm *= i == 0 || i == 3 ? v * v : v;
    }
    a->scale = 1 / sqrt(norm);
}

void sample(Meter *m, double l, double r)
{
    Weight *a = &m->a;
    for (int ch = 0; ch < 2; ch++) {
        double x = ch ? r : l;
        if (!isfinite(x))
            x = 0;
        m->sum.flat[ch] += x * x;
        m->sum.peak = fmax(m->sum.peak, fabs(x));
        double *s = a->state[ch];
        for (int i = 0; i < 6; i++) {
            double y = x + s[i];
            int k = i == 0 ? 0 : i >= 4 ? 3 : i - 1;
            s[i] = a->p[k] * y + (i >= 4 ? x : -x);
            if (fabs(s[i]) < 1e-30)
                s[i] = 0;
            x = y;
        }
        x *= a->scale;
        m->sum.weighted[ch] += x * x;
    }
    m->count++;
}

Energy collect(Meter *m)
{
    Energy e = m->sum;
    e.seconds = (double)m->count / m->rate;
    for (int ch = 0; ch < 2; ch++) {
        e.flat[ch] /= m->count;
        e.weighted[ch] /= m->count;
    }
    m->sum = (Energy){0};
    m->count = 0;
    return e;
}

void limiter_init(Limiter *l, unsigned rate)
{
    memset(l, 0, sizeof *l);
    meter_init(&l->detector, rate);
    l->next = l->gain = l->end = 1;
}

/* A transient needs a quick recovery. A recurring beat needs a nearly
 * constant trim through the gaps. Find the two strongest reductions at
 * least 80 ms apart, requiring one in the last 650 ms. The smaller is
 * the recurring level. A single spike cannot set a long hold on its own. */
static double recurring(const Limiter *l)
{
    unsigned peak = 0, n = sizeof l->demand / sizeof *l->demand;
    double a = 0, b = 0;
    unsigned sustained = 0;
    for (unsigned i = 0; i < 65; i++) {
        double x = l->demand[(l->cursor + n - 1 - i) % n];
        if (x > a) {
            peak = i;
            a = x;
        }
    }
    if (a == 0)
        return 0;
    for (unsigned i = 0; i < n; i++) {
        double x = l->demand[(l->cursor + n - 1 - i) % n];
        if (i >= peak && i < peak + 20 && x > 0 && x >= a - 3)
            sustained++;
        if (i + 8 <= peak || peak + 8 <= i)
            b = fmax(b, x);
    }
    /* Recover sooner after a sustained passage than between beats. */
    if (peak >= 15 && sustained >= 16)
        return 0;
    return fmin(a, b);
}

static double envelope(Limiter *l, double required, bool quiet)
{
    unsigned n = sizeof l->demand / sizeof *l->demand;
    l->demand[l->cursor] = required;
    l->cursor = (l->cursor + 1) % n;
    l->quiet = quiet ? l->quiet + 1 : 0;
    if (l->quiet == 15)
        memset(l->demand, 0, sizeof l->demand);

    /* Work in dB. A fixed linear gain increment would release much
     * faster on loud tracks, causing audible breathing between beats. */
    double r = l->reduction;
    if (required >= r) {
        l->hold = 4;
        r = required;
    } else if (l->hold) {
        l->hold--;
    } else {
        double excess = r - fmax(required, recurring(l));
        double step = excess > 0 ? fmin(.45, .05 + .08 * excess) : .012;
        if (l->quiet >= 15)
            step = 1;
        r = fmax(required, r - step);
    }
    l->reduction = r;
    return power(-.5 * r);
}

/* Apply a tighter target to both blocks already in flight, including
 * partway through a block. Never raise gain on a relaxed target here. */
static void retarget(Limiter *l, double target)
{
    if (target < l->target) {
        double current = l->energy[(l->index + 1) % 3];
        double next = l->energy[(l->index + 2) % 3];
        if (current > target)
            l->gain = fmin(l->gain, sqrt(target / current));
        if (next > target)
            l->next = fmin(l->next, sqrt(target / next));
        l->end = fmin(l->end, fmin(l->gain, l->next));
        l->reduction = fmax(l->reduction, -db(l->end * l->end));
    }
    l->target = target;
}

void reduce(Limiter *l, float left, float right, float *ol, float *oright, double target)
{
    if (!(target > 0)) {
        /* Discard delayed audio when a route is invalidated or muted. */
        if (l->target) {
            bool flat = l->flat;
            limiter_init(l, l->detector.rate);
            l->flat = flat;
        }
        *ol = *oright = 0;
        return;
    }
    if (target != l->target)
        retarget(l, target);
    Meter *m = &l->detector;
    unsigned n = m->rate / 100, i = m->count;
    unsigned write = l->index, read = (write + 1) % 3;
    /* Smoothstep has zero slope at both ends and cannot overshoot. */
    double t = (double)(i + 1) / n;
    double gain = l->gain + (l->end - l->gain) * (t * t * (3 - 2 * t));
    *ol = l->delay[read][0][i] * gain;
    *oright = l->delay[read][1][i] * gain;
    if (!isfinite(left) || !isfinite(right))
        left = right = 0;
    l->delay[write][0][i] = left;
    l->delay[write][1][i] = right;
    sample(m, left, right);
    if (m->count == n) {
        Energy e = collect(m);
        double energy = l->energy[write] = louder(l->flat ? e.flat : e.weighted);
        double bound = fmin(1, 0.98 / fmax(1e-12, e.peak));
        bound = fmin(bound, sqrt(target / fmax(1e-24, energy)));
        double trim = envelope(l, -db(bound * bound), louder(e.flat) < 1e-9);
        /* Two blocks of lookahead keep both endpoints of each playing
         * ramp below its hard bound, independently of the release law. */
        l->index = read;
        l->gain = l->end;
        l->end = fmin(trim, fmin(bound, l->next));
        l->next = bound;
    }
}
