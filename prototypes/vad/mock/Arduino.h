// Host stand-in for Arduino.h: just what audio_in.cpp uses.
#pragma once

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

struct SerialMock {
  bool verbose = false;
  template <typename... A>
  void printf(const char* fmt, A... a) {
    if (verbose) ::printf(fmt, a...);
  }
  void println(const char* s) {
    if (verbose) ::puts(s);
  }
};
inline SerialMock Serial;

inline uint32_t millis() { return 0; }
