// Message bus. The device subscribes to a few small commands from the home
// server over MQTT: the light strip and later spoken messages from the phone.
//
// The payloads are plain CSV, not JSON. The strip command is five numbers; a
// JSON parser on the device would cost flash and RAM for nothing.
#pragma once

#include <Arduino.h>

namespace bus {

/** Connects to the broker; call once from setup. */
bool begin();

/** Reconnects when needed and pumps incoming messages; call from the loop. */
void maintain(uint32_t now);

/** True while the broker connection is up. */
bool connected();

/** Tells whether the device was switched off from the phone. */
bool paused();

/** Returns the volume step, 0 silent to 10 full. */
int volumeStep();

/** Tells whether the device should dim down for the night. */
bool night();

/**
 * Hands over a pending message id from ``desk/<id>/say``.
 *
 * Only the newest one is kept: two phone messages arriving during a
 * conversation should not queue up as a backlog.
 *
 * @param out  Destination for the id.
 * @param max  Capacity including the terminator.
 * @return true when an id was waiting.
 */
bool takeAnnounce(char* out, size_t max);

}  // namespace bus
