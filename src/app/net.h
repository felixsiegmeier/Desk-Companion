// HTTP client for the companion service.
//
// A turn is sent as a raw WAV body; the reply arrives as a streamed WAV. The
// device plays the audio while it is still arriving.
#pragma once

#include <Arduino.h>

namespace net {

/** Connects to WiFi. Returns false on the first attempt failing. */
bool begin();

/** Returns true while the WiFi link is up. */
bool wifiConnected();

/** Retries the WiFi connection when it dropped; call from the main loop. */
void maintain(uint32_t now);

/**
 * Sends one turn and prepares the reply stream.
 *
 * @param pcm       Recorded mono samples.
 * @param count     Number of samples.
 * @param rate      Sample rate of the recording.
 * @return true when the server answered with audio.
 */
bool startTurn(const int16_t* pcm, size_t count, uint32_t rate);

/**
 * Fetches a stored spoken message and prepares it for playback.
 *
 * Used for phone messages: the server announces an id over MQTT, the audio
 * itself arrives over HTTP because it can be long.
 *
 * @param ident  Message id from the broker.
 * @return true when the server answered with audio.
 */
bool startSay(const char* ident);

/**
 * Reads the next piece of reply audio.
 *
 * @param buffer     Destination for mono samples.
 * @param maxFrames  Capacity in frames.
 * @param frames     Receives the number of frames read.
 * @return false when the reply ended or the connection broke.
 */
bool readAudio(int16_t* buffer, size_t maxFrames, size_t* frames);

/** Sample rate of the reply, parsed from its WAV header. */
uint32_t replyRate();

/**
 * Returns the emotion the server sent in the ``X-Emotion`` header.
 *
 * Empty when the header was missing, which the firmware shows as neutral.
 */
const char* emotion();

/** Closes the connection. */
void endTurn();

}  // namespace net
