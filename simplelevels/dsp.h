#pragma once
#include <math.h>
#include <stdbool.h>
#include <stdint.h>

#define MAX_RATE 192000
typedef struct {
    double p[4], scale;
    double state[2][6];
} Weight;

typedef struct {
    double flat[2], weighted[2], peak, seconds;
} Energy;

typedef struct {
    Weight a;
    Energy sum;
    unsigned rate, count;
} Meter;

typedef struct {
    Meter detector;
    float delay[3][2][MAX_RATE / 100];
    unsigned index;
    bool flat;
    double gain, end, next, target, energy[3];
    double demand[120], reduction;
    unsigned cursor, hold, quiet;
} Limiter;

static inline double db(double power) { return 10 * log10(fmax(power, 1e-16)); }
static inline double power(double dB) { return pow(10, dB / 10); }
static inline double dose(double seconds, double dba) { return seconds * power(dba - 80) / (40 * 3600); }
static inline double louder(const double e[2]) { return fmax(e[0], e[1]); }

void meter_init(Meter *m, unsigned rate);
void sample(Meter *m, double l, double r);
Energy collect(Meter *m);
void limiter_init(Limiter *l, unsigned rate);
void reduce(Limiter *l, float left, float right, float *ol, float *oright, double target);
