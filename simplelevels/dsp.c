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

/* With two blocks of lookahead both ends of the linear gain ramp are
 * bounded by the safe gain of the playing block. Release over ~0.8 s.
 * target is a power ratio at the physical sink input. */
void reduce(Limiter *l, float left, float right, float *ol, float *oright, double target)
{
    Meter *m = &l->detector;
    unsigned n = m->rate / 100, i = m->count;
    unsigned write = l->index, read = (write + 1) % 3;
    double gain = l->gain + (l->end - l->gain) * (i + 1) / n;
    *ol = l->delay[read][0][i] * gain;
    *oright = l->delay[read][1][i] * gain;
    if (!isfinite(left) || !isfinite(right))
        left = right = 0;
    l->delay[write][0][i] = left;
    l->delay[write][1][i] = right;
    sample(m, left, right);
    if (m->count == n) {
        Energy e = collect(m);
        double bound = fmin(1, 0.98 / fmax(1e-12, e.peak));
        bound = fmin(bound, sqrt(target / fmax(1e-24, louder(l->flat ? e.flat : e.weighted))));
        l->index = read;
        l->gain = l->end;
        double release = l->gain + (1 - l->gain) * 0.01242;
        l->end = fmin(release, fmin(bound, l->next));
        l->next = bound;
    }
}
