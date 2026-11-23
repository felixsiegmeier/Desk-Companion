// Speaker output. Plays 16-bit mono PCM from RAM in small chunks so the UI can
// keep running between writes.
#pragma once

#include <Arduino.h>

namespace audio_out {

/** Prepares I2S1 in playback mode. */
bool begin();

/** Starts playing a buffer. The data must stay valid until finished(). */
void start(const int16_t* samples, size_t count, uint32_t rate);

/** Writes one chunk. Returns true while playback is running. */
bool poll();

/** Stops playback immediately and silences the amp. */
void stop();

/** Returns true while audio is still being written. */
bool busy();

/** Returns the level of the last chunk, 0..1, for the speaking mouth. */
float level();

/** Sets the playback gain, 0 silent, 1 full. Applies to everything. */
void setVolume(float gain);

/** Plays a short sine blip; blocking, used for feedback tones. */
void tone(float hz, uint16_t ms, float amplitude = 0.18f);

/** Prepares the amplifier for a streamed reply at the given rate. */
bool streamBegin(uint32_t rate);

/** Writes one block of mono samples; duplicated to both channels. */
void streamWrite(const int16_t* mono, size_t frames);

/** Ends the stream, silences the amplifier and switches it off. */
void streamEnd();

}  // namespace audio_out
