// Device log: everything the firmware prints goes to USB serial and, once Wi-Fi
// is up, to a TCP port 23. With the enclosure closed, monitor it over the
// network: nc <device-ip> 23. One reader at a time; if a reader is slow, bytes
// are dropped rather than stalling the loop.
#pragma once

#include <Print.h>

namespace devlog {

class DevLog : public Print {
 public:
  size_t write(uint8_t c) override;
  size_t write(const uint8_t* buffer, size_t size) override;
};

/** Opens the log port once Wi-Fi is up and accepts a reader. Call every tick. */
void maintain();

}  // namespace devlog

/** The log stream; used like Serial. */
extern devlog::DevLog Log;
