// The state machine that ties button, microphone, speaker, face and LED
// together. A turn is started by the button; afterwards the device keeps the
// microphone open for a few seconds so a follow-up needs no second press.
#pragma once

namespace companion {

/** Initialises every peripheral. Returns false if one of them fails. */
bool begin();

/** Advances the state machine; call from the main loop. */
void tick();

}  // namespace companion
