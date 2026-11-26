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
 * @param followUp  True when the turn started in the latch, not at the button.
 * @return true when the server answered with audio.
 */
bool startTurn(const int16_t* pcm, size_t count, uint32_t rate, bool followUp);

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

/**
 * Downloads a short WAV into memory and closes the connection.
 *
 * Used for the fallback sentence that must play when the server is otherwise
 * unreachable, so it is fetched while everything still works.
 *
 * @param path       Request path, e.g. "/phrase/offline".
 * @param buffer     Destination for mono samples, in PSRAM.
 * @param maxFrames  Capacity in frames.
 * @param frames     Receives the number of frames stored.
 * @param rate       Receives the sample rate from the WAV header.
 * @return true when audio arrived.
 */
bool fetchPhrase(const char* path, int16_t* buffer, size_t maxFrames,
                 size_t* frames, uint32_t* rate);

/**
 * Tells whether the last turn was declined by the model.
 *
 * The service answers 204 when it decided the speech was not addressed to the
 * robot; the device then stays silent instead of showing an error.
 */
bool aborted();

/**
 * Tells whether the server asked the device to stop following up.
 *
 * The service sets ``X-Listen: stop`` when the last answers made no sense in a
 * row, the signature of speech from another room. The answer is still played;
 * afterwards the device goes idle instead of arming another latch.
 */
bool listenStop();

/**
 * Reports one event to the server as a GET with a query string.
 *
 * Fire and forget: the reply is not read, and a failure only costs the log line.
 *
 * Args:
 *   query: URL-encoded parameters, without the leading '?'.
 *
 * Returns:
 *   bool: True if the request was written.
 */
bool sendEvent(const char* query);

/** Closes the connection. */
void endTurn();

}  // namespace net
