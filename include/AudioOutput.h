// Minimal audio sink interface expected by ESP8266SAM.
//
// The library normally depends on earlephilhower/ESP8266Audio. That library
// ships its own I2S driver, which would collide with the IDF 5 driver used by
// the other sketches here. SAM only calls SetRate() and ConsumeSample(), so
// this header provides exactly that.

#pragma once

#include <stdint.h>

/** Audio sink with the calls ESP8266SAM makes. */
class AudioOutput {
 public:
  virtual ~AudioOutput() {}

  /** Opens the sink. SAM calls this once per utterance. */
  virtual bool begin() { return true; }

  /** Requests a channel count. SAM always asks for one. */
  virtual bool SetChannels(int channels) {
    (void)channels;
    return true;
  }

  /** Requests an output sample rate. Returns false if it cannot be honoured. */
  virtual bool SetRate(int hz) {
    (void)hz;
    return true;
  }

  /** Consumes one stereo frame. Returns false when the sink is full. */
  virtual bool ConsumeSample(int16_t sample[2]) = 0;
};
