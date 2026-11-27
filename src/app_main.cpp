// Desk Companion firmware entry point.
//
// Build with: pio run -e companion -t upload
#include "app/devlog.h"
#include <Arduino.h>

#include "app/companion.h"

void setup() {
  Serial.begin(115200);
  delay(200);
  Log.println();
  Log.println("Desk Companion - firmware");
  if (!companion::begin()) {
    Log.println("init failed, check the wiring");
  }
}

void loop() { companion::tick(); }
