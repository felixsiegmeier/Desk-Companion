#include "devlog.h"

#include <Arduino.h>
#include <WiFi.h>
#include <lwip/sockets.h>

devlog::DevLog Log;

namespace devlog {

namespace {

constexpr uint16_t kPort = 23;

WiFiServer gServer(kPort);
WiFiClient gReader;
bool gOpen = false;

}  // namespace

size_t DevLog::write(uint8_t c) {
  return write(&c, 1);
}

size_t DevLog::write(const uint8_t* buffer, size_t size) {
  Serial.write(buffer, size);
  if (gReader && gReader.connected()) {
    // WiFiClient::write waits for room; a slow reader must not stall the loop.
    // Print::availableForWrite() is 0 for sockets, so send without waiting and
    // drop what does not fit.
    ::send(gReader.fd(), buffer, size, MSG_DONTWAIT);
  }
  return size;
}

void maintain() {
  if (!gOpen && WiFi.status() == WL_CONNECTED) {
    gServer.begin();
    gOpen = true;
  }
  if (!gOpen) {
    return;
  }
  if (gReader && gReader.connected()) {
    return;
  }
  WiFiClient next = gServer.available();
  if (next) {
    gReader = next;
    gReader.print("Desk Companion log, device ");
    gReader.println(WiFi.localIP().toString());
  }
}

}  // namespace devlog
