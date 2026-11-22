#include "bus.h"

#include <PubSubClient.h>
#include <WiFi.h>

#include "secrets.h"
#include "ui.h"

namespace bus {
namespace {

constexpr uint16_t kBrokerPort = 1883;
constexpr uint32_t kRetryMs = 5000;
constexpr size_t kBufferBytes = 96;

WiFiClient gWifi;
PubSubClient gClient(gWifi);
uint32_t gLastAttempt = 0;
bool gTrying = false;

/** Splits "255,240,220,0.8,30" into its parts. */
uint8_t parse(const char* payload, float out[5]) {
  uint8_t count = 0;
  const char* cursor = payload;
  while (count < 5 && cursor != nullptr && *cursor != 0) {
    char* end = nullptr;
    out[count] = strtof(cursor, &end);
    if (end == cursor) {
      break;
    }
    ++count;
    cursor = (*end == ',') ? end + 1 : nullptr;
  }
  return count;
}

/** Handles one message on desk/<id>/light: r,g,b,level,seconds. */
void onLight(const uint8_t* payload, unsigned int length) {
  char text[kBufferBytes] = {};
  const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
  memcpy(text, payload, take);

  float parts[5] = {};
  if (parse(text, parts) < 5) {
    Serial.printf("mqtt: bad light '%s'\n", text);
    return;
  }
  const uint8_t r = static_cast<uint8_t>(constrain(parts[0], 0, 255));
  const uint8_t g = static_cast<uint8_t>(constrain(parts[1], 0, 255));
  const uint8_t b = static_cast<uint8_t>(constrain(parts[2], 0, 255));
  const float level = parts[3] < 0.0f ? 0.0f : (parts[3] > 1.0f ? 1.0f : parts[3]);
  const uint32_t seconds = parts[4] < 0 ? 0 : static_cast<uint32_t>(parts[4]);

  Serial.printf("mqtt: light %u,%u,%u at %.2f for %us\n", r, g, b, level,
                static_cast<unsigned>(seconds));
  ui::setLightOverride(r, g, b, level, seconds * 1000);
}

/** Dispatches an incoming message. */
void onMessage(char* topic, uint8_t* payload, unsigned int length) {
  const char* prefix = "desk/";
  const char* slash = strrchr(topic, '/');
  if (slash == nullptr) {
    return;
  }
  if (strcmp(slash + 1, "light") == 0 && strncmp(topic, prefix, 5) == 0) {
    onLight(payload, length);
  }
}

/** Closes and reopens the broker connection. */
bool connectBroker() {
  char clientId[32];
  snprintf(clientId, sizeof(clientId), "desk-%s", kDeviceId);
  if (!gClient.connect(clientId)) {
    return false;
  }
  char topic[48];
  snprintf(topic, sizeof(topic), "desk/%s/light", kDeviceId);
  gClient.subscribe(topic);
  Serial.printf("mqtt: %s\n", topic);
  return true;
}

}  // namespace

bool begin() {
  gClient.setServer(kServerHost, kBrokerPort);
  gClient.setBufferSize(kBufferBytes);
  gClient.setCallback(onMessage);
  gLastAttempt = millis() - kRetryMs;
  gTrying = connectBroker();
  return gTrying;
}

void maintain(uint32_t now) {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (!gClient.connected()) {
    if (now - gLastAttempt < kRetryMs) {
      return;
    }
    gLastAttempt = now;
    gClient.disconnect();
    gTrying = connectBroker();
    return;
  }
  gClient.loop();
}

bool connected() { return gClient.connected(); }

}  // namespace bus
