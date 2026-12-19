#pragma once
#include "levels.h"

void audio_start(void);
void audio_stop(void);
void discover(View *v);
void route(View *v, double target);
bool input_energy(Energy *e);
void reset_audio(void);
