#include "../simplelevels/dsp.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
static void near(double x, double expected, double tol)
{
    if (!(fabs(x - expected) < tol)) {
        fprintf(stderr, "%.6f vs %.6f (tolerance %.6f)\n", x, expected, tol);
        abort();
    }
}
static void tone(unsigned rate, int hz, double expected)
{
    Meter m;
    meter_init(&m, rate);
    for (unsigned i = 0; i < rate; i++) {
        double s = .5 * sin(2 * M_PI * i * hz / rate);
        sample(&m, s / 2, s);
        if (i == rate / 2 - 1)
            collect(&m);
    }
    Energy e = collect(&m);
    near(db(e.flat[1]), -9.0309, .001);
    near(db(e.flat[0]), -15.0515, .001);
    near(db(e.weighted[1] / e.flat[1]), expected, .45);
    near(e.seconds, .5, 1e-6);
}
static void attenuation(unsigned rate)
{
    Limiter l;
    limiter_init(&l, rate);
    Meter m;
    meter_init(&m, rate);
    double peak = 0;
    for (unsigned i = 0; i < 4 * rate; i++) {
        float x = (i < 2 * rate ? .0001 : 2) * sin(2 * M_PI * 1000 * i / rate);
        float a, b;
        reduce(&l, x, x / 2, &a, &b, .0001);
        near(a, b * 2, 1e-6);
        peak = fmax(peak, fabs(a));
        if (i >= 3 * rate)
            sample(&m, a, b);
    }
    Energy e = collect(&m);
    near(db(e.weighted[0]), -40, .05);
    assert(peak < .015);
    for (int i = 0; i < 100000; i++) {
        float a, b;
        reduce(&l, i == 24000 ? 9 : 0, 0, &a, &b, 1.);
        assert(isfinite(a) && fabs(a) <= .981 && (i <= (int)rate / 50 || b == 0));
    }
}
/* A quiet track followed by loud bass. Include the very first loud block
 * and put the louder channel on the right to catch a left-only detector. */
static void track_jump(unsigned rate)
{
    Limiter l;
    limiter_init(&l, rate);
    l.flat = true;
    unsigned block = rate / 100;
    double sum = 0, target = power(65 - 79.9);
    for (unsigned i = 0; i < rate * 2; i++) {
        float x = (i < rate ? .01 : .97) * sin(2 * M_PI * 100 * i / rate);
        float left, right;
        reduce(&l, x / 2, x, &left, &right, target);
        near(left * 2, right, 1e-6);
        sum += right * right;
        if ((i + 1) % block == 0) {
            assert(sum / block <= target * 1.00001);
            if (i + 1 == rate)
                near(db(sum / block), -43.0103, .001);
            if (i >= rate + 2 * block)
                near(db(sum / block) + 79.9, 65, .001);
            sum = 0;
        }
    }
}
/* A fixed backing under 120 BPM hits. Measure the actual output
 * excluding the hits, their lookahead ramps and the initial lock-in. */
static double beat(unsigned rate, double volume)
{
    Limiter l;
    limiter_init(&l, rate);
    l.flat = true;
    unsigned block = rate / 100, count = 0;
    double minimum = 1, maximum = 0, mean = 0;
    for (int k = 0; k < 600; k++) {
        double sum = 0;
        for (unsigned i = 0; i < block; i++) {
            float x = volume * (k % 50 < 3 ? .49 : .09) * sin(2 * M_PI * i * 1000 / rate);
            float a, b;
            reduce(&l, x, x, &a, &b, .01);
            sum += a * a;
        }
        double rms2 = sum / block;
        assert(rms2 <= .010001);
        if (k >= 300 && k % 50 >= 5) {
            minimum = fmin(minimum, rms2);
            maximum = fmax(maximum, rms2);
            mean += rms2;
            count++;
        }
    }
    assert(db(maximum) - db(minimum) < .6);
    return db(mean / count);
}

static void controls(unsigned rate)
{
    Limiter l;
    limiter_init(&l, rate);
    l.flat = true;
    unsigned block = rate / 100;
    for (unsigned i = 0; i < rate * 3; i++) {
        float a, b;
        /* Change the ceiling halfway through a block while limiting.
         * Both already queued blocks must obey the tighter ceiling. */
        bool tight = i >= rate + block / 2;
        float x = i < 2 * rate ? .5f : .01f;
        reduce(&l, x, x, &a, &b, tight ? .0025 : .01);
        if (i >= rate && i < 2 * rate)
            near(a, tight ? .05 : .1, 1e-5);
        if (i > 2.95 * rate)
            near(a, .01, 1e-5);
    }
    float a, b;
    reduce(&l, .9, .9, &a, &b, 0);
    assert(a == 0 && b == 0);
    for (unsigned i = 0; i < block * 3; i++) {
        reduce(&l, 0, 0, &a, &b, .01);
        assert(a == 0 && b == 0);
    }
    /* An isolated loud hit should release faster than repeated hits. */
    for (unsigned i = 0; i < rate * 6 / 10; i++) {
        float x = i < block ? .5f : .01f;
        reduce(&l, x, x, &a, &b, .01);
    }
    near(a, .01, .0001);
}
int main(void)
{
    unsigned rates[] = {44100, 48000, 96000, 192000};
    for (unsigned i = 0; i < 4; i++) {
        tone(rates[i], 1000, 0);
        tone(rates[i], 100, -19.1);
        tone(rates[i], 20, -50.5);
        tone(rates[i], 4000, 1);
        attenuation(rates[i]);
        track_jump(rates[i]);
        near(beat(rates[i], 1), beat(rates[i], 2), .05);
        controls(rates[i]);
    }
    near(dose(144000, 80), 1, 1e-9);
    near(dose(14400, 90), 1, 1e-9);
    near(dose(72000, 80) + dose(72000, 90), 5.5, 1e-9);
    near(db((power(80) + power(90)) / 2), 87.4036, .001);
    puts("OK A-weighting, stereo RMS, energy, dose, lookahead, stereo image, track jumps, adaptive release, gain changes and clipping");
}
