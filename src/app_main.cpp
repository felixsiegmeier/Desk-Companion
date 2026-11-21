// Desk Companion firmware entry point.
//
// Build with: pio run -e companion -t upload
#include <Arduino.h>

#include "app/companion.h"

void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println();
  Serial.println("Desk Companion - firmware");
  if (!companion::begin()) {
    Serial.println("init failed, check the wiring");
  }
}

void loop() { companion::tick(); }
