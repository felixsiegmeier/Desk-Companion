// Host stand-in for the bits of Arduino.h that face.cpp uses.
#pragma once

#include <stdint.h>
#include <stdlib.h>

inline long random(long lo, long hi) {
  return lo + (hi > lo ? static_cast<long>(rand() % (hi - lo)) : 0);
}
