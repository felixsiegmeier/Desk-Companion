#include "companion.h"

#include "devlog.h"

#include <ArduinoOTA.h>
#include <Arduino.h>
#include <esp_heap_caps.h>

#include "audio_in.h"
#include "bus.h"
#include "net.h"
#include "audio_out.h"
#include "pins.h"
#include "secrets.h"
#include "ui.h"

namespace companion {
namespace {

// How long the mic stays open after the robot finished speaking. A slow child
// was still starting a sentence when four seconds ran out; six leaves room for
// an answer that arrives late.
constexpr uint32_t kLatchMs = 6000;
// Silence after playback before the mic opens; the amplifier and room ring.
constexpr uint32_t kTailMs = 300;
// Longest wait for the speaker's ring to settle before the latch starts anyway.
constexpr uint32_t kTailWaitMs = 2200;
// Assume the amplifier is still settling; the VAD stays blind for this long.
constexpr uint32_t kLatchGuardMs = 350;
// How many hands-free turns the latch may chain after one button press. A
// family talking in the next room with the door open kept the robot answering
// for six turns in a row; four is a real conversation and still a bound. A
// button press resets it.
constexpr uint8_t kMaxFollowUps = 4;
// Placeholder for the network round trip until the HTTP client exists.
// Small pause before the blocking HTTP call so the LED switches visibly.
constexpr uint32_t kThinkingMs = 150;
// One read per loop pass. The pass also redraws the face, and a full frame
// costs about 33 ms (draw 7 ms, display push 24 ms at 40 MHz SPI). The chunk
// must outlast that, or the I2S ring drains between passes and the voice
// stretches: 480 frames are only 22 ms at 22.05 kHz, and the reply played
// 1.73x too slow. 1600 frames are 73 ms, enough cover for a redraw and a
// stumble.
constexpr size_t kAudioFrames = 1600;

int16_t gAudioBuf[kAudioFrames];
int16_t* gPhrase = nullptr;
size_t gPhraseFrames = 0;
uint32_t gPhraseRate = 22050;
bool gPhraseReady = false;
int16_t* gPausedPhrase = nullptr;
size_t gPausedFrames = 0;
uint32_t gPausedRate = 22050;
bool gPausedReady = false;
uint32_t gPhraseAttempt = 0;
constexpr uint32_t kErrorMs = 2000;
constexpr uint32_t kDebounceMs = 40;
// The fallback sentence is fetched at boot and kept in PSRAM: it has to play
// exactly when the server cannot be reached.
constexpr uint32_t kPhraseRetryMs = 5000;
constexpr size_t kPhraseSeconds = 10;

enum class State : uint8_t {
  kIdle,
  kListening,
  kThinking,
  kSpeaking,
  kLatch,
  kPaused,    // switched off from the phone
  kAnnounce,  // a message from the phone is playing
  kError,
};

State gState = State::kIdle;
uint32_t gStateSince = 0;
uint32_t gLatchStart = 0;
uint32_t gPlaybackDone = 0;
// The mic already listens during the speaker's ring-down, after the reply.
bool gTailCapture = false;
bool gCaptureRunning = false;

bool gRawPressed = false;
bool gStablePressed = false;
uint32_t gRawChangeMs = 0;
bool gPressEvent = false;
bool gBackToPaused = false;
bool gNightEnded = false;
// True when this turn started from the latch or an announcement, not from a
// fresh button press. The service keeps night mode on for such a turn.
bool gFollowUp = false;
// Follow-up turns chained since the last button press, against kMaxFollowUps.
uint8_t gFollowUps = 0;

// Level trace of the tail-and-latch window, reported with the latch outcome.
// The enclosure is closed, there is no serial port any more, so the device has
// to carry its own diagnostics: sample 0 is the speaker's ring at the moment
// the microphone is armed, and the jump that starts a turn is visible as the
// sample it happened at.
constexpr uint32_t kTraceStepMs = 100;
constexpr size_t kTraceMax = 64;  // 6.4 s: the tail, the settle and the latch
uint16_t gTrace[kTraceMax] = {};
size_t gTraceCount = 0;
uint32_t gTraceMs = 0;
int16_t gTraceTrigger = -1;

void traceReset(uint32_t now) {
  gTraceCount = 0;
  gTraceMs = now;
  gTraceTrigger = -1;
}

void traceSample(uint32_t now) {
  if (gTraceCount < kTraceMax && now - gTraceMs >= kTraceStepMs) {
    gTraceMs = now;
    gTrace[gTraceCount++] = static_cast<uint16_t>(audio_in::lastRms());
  }
}

/** Writes the trace as a comma-separated list of rms values. */
void traceText(char* out, size_t size) {
  size_t used = 0;
  out[0] = '\0';
  for (size_t i = 0; i < gTraceCount; ++i) {
    const int written = snprintf(out + used, size - used, i ? ",%u" : "%u",
                                 static_cast<unsigned>(gTrace[i]));
    if (written < 0 || static_cast<size_t>(written) >= size - used) {
      break;
    }
    used += static_cast<size_t>(written);
  }
}

const char* stateName(State state) {
  switch (state) {
    case State::kIdle:
      return "idle";
    case State::kListening:
      return "listening";
    case State::kThinking:
      return "thinking";
    case State::kSpeaking:
      return "speaking";
    case State::kLatch:
      return "latch";
    case State::kPaused:
      return "paused";
    case State::kAnnounce:
      return "announce";
    case State::kError:
      return "error";
  }
  return "?";
}

void enter(State state, uint32_t now) {
  gState = state;
  gStateSince = now;
  gPlaybackDone = 0;
  gTailCapture = false;
  Log.printf("state: %s\n", stateName(state));
}

void stopCapture() {
  if (gCaptureRunning) {
    audio_in::endCapture();
    gCaptureRunning = false;
  }
}

/**
 * Tells the server how the latch ended and the levels that decided it.
 *
 * Latch problems used to be guessed from the child's account. Now every latch
 * leaves one line in the server log: "none" (nobody answered) or "follow-up".
 */
void reportLatch(const char* result) {
  char trace[kTraceMax * 6 + 1];
  traceText(trace, sizeof(trace));
  char query[240 + sizeof(trace)];
  snprintf(query, sizeof(query),
           "device=%s&result=%s&baseline=%.0f&wake=%.0f&peak=%.0f&last=%.0f"
           "&loudest=%.0f&settled=%lu&trig=%d&trace=%s",
           kDeviceId, result, audio_in::baseline(), audio_in::wakeLevel(),
           audio_in::peakLevel(), audio_in::lastRms(), audio_in::loudestLevel(),
           static_cast<unsigned long>(audio_in::settledMs()),
           static_cast<int>(gTraceTrigger), trace);
  net::sendEvent(query);
}

/**
 * Accepts over-the-air firmware updates once Wi-Fi is up.
 *
 * The new image goes to the inactive slot, so a failed upload leaves the
 * working firmware in place. Flashing over USB still works.
 */
void serviceOta() {
  static bool started = false;
  if (!started && net::wifiConnected()) {
    ArduinoOTA.setHostname(kDeviceId);
    ArduinoOTA.setPassword(kOtaPassword);
    ArduinoOTA.begin();
    started = true;
  }
  if (started) {
    ArduinoOTA.handle();
  }
}

void startCapture(uint32_t guardMs = 600, bool strict = false) {
  audio_in::startCapture(guardMs, strict);
  gCaptureRunning = true;
  // Every capture starts the diagnostic trace: a latch report is written from
  // whichever path armed the microphone, the reply's tail or an announcement.
  traceReset(millis());
}

void startListening(uint32_t now) {
  startCapture();
  ui::setState(ui::State::kListening);
  enter(State::kListening, now);
}

void toIdle(uint32_t now) {
  stopCapture();
  audio_out::stop();
  ui::setState(ui::State::kIdle);
  enter(State::kIdle, now);
}

void pollButton(uint32_t now) {
  const bool raw = digitalRead(pins::kButton) == LOW;
  if (raw != gRawPressed) {
    gRawPressed = raw;
    gRawChangeMs = now;
  }
  if (gRawPressed == gStablePressed || now - gRawChangeMs < kDebounceMs) {
    return;
  }
  gStablePressed = gRawPressed;
  if (gStablePressed) {
    gPressEvent = true;
  }
}

void handlePress(uint32_t now) {
  if (!gPressEvent) {
    return;
  }
  gPressEvent = false;
  // Any interaction ends the night: the child is awake again.
  gNightEnded = true;
  gFollowUp = false;
  gFollowUps = 0;  // a button press starts a fresh hands-free budget

  if (gState == State::kPaused) {
    // Switched off: answer with the stored sentence, never open the mic.
    if (gPausedReady) {
      audio_out::start(gPausedPhrase, gPausedFrames, gPausedRate);
    } else {
      audio_out::tone(300, 180, 0.2f);
    }
    return;
  }

  if (gState == State::kSpeaking || gState == State::kAnnounce) {
    net::endTurn();
    audio_out::stop();
    startListening(now);  // barge-in: cut the answer, listen again
  } else if (gState == State::kIdle || gState == State::kLatch) {
    stopCapture();
    startListening(now);
  }
}

}  // namespace

bool begin() {
  pinMode(pins::kButton, INPUT_PULLUP);

  if (!ui::begin()) {
    Log.println("ui init failed");
  }
  if (!audio_out::begin()) {
    Log.println("amp init failed");
    return false;
  }
  if (!audio_in::begin()) {
    Log.println("mic init failed");
    return false;
  }
  if (!net::begin()) {
    Log.println("wifi init failed, will retry");
  }
  if (!bus::begin()) {
    Log.println("mqtt unavailable, will retry");
  }
  ui::setState(ui::State::kIdle);
  enter(State::kIdle, millis());
  return true;
}

void tick() {
  const uint32_t now = millis();
  serviceOta();
  pollButton(now);
  handlePress(now);
  // The link must come up even while the child is speaking into the device:
  // maintenance only in idle meant the first press after power on had no WLAN.
  net::maintain(now);
  devlog::maintain();
  bus::maintain(now);
  // Ten steps from the phone or by voice; the default stays at 8 until the
  // service says otherwise.
  audio_out::setVolume(bus::volumeStep() / 10.0f);

  // Night mode is display-only. The first press ends it here and now; the
  // service learns about it with the turn and clears its flag, so the next
  // publish does not bring the darkness back.
  if (!bus::night()) {
    gNightEnded = false;
  }
  ui::setNight(bus::night() && !gNightEnded);

  // The pause switch is authoritative: it overrides whatever the device wanted
  // to do next, and it works from the phone without anyone at the desk.
  const bool wantPaused = bus::paused();
  if (wantPaused && gState != State::kPaused && gState != State::kAnnounce) {
    stopCapture();
    audio_out::stop();
    net::endTurn();
    ui::setState(ui::State::kPaused);
    enter(State::kPaused, now);
  } else if (!wantPaused && gState == State::kPaused) {
    Log.println("state: awake");
    toIdle(now);
  }

  switch (gState) {
    case State::kIdle: {
      if (!(gPhraseReady && gPausedReady) && net::wifiConnected() &&
          now - gPhraseAttempt > kPhraseRetryMs) {
        gPhraseAttempt = now;
        if (gPhrase == nullptr) {
          gPhrase = static_cast<int16_t*>(heap_caps_malloc(
              kPhraseSeconds * 22050 * sizeof(int16_t), MALLOC_CAP_SPIRAM));
        }
        if (gPausedPhrase == nullptr) {
          gPausedPhrase = static_cast<int16_t*>(heap_caps_malloc(
              kPhraseSeconds * 22050 * sizeof(int16_t), MALLOC_CAP_SPIRAM));
        }
        if (gPhrase != nullptr &&
            net::fetchPhrase("/phrase/offline", gPhrase,
                             kPhraseSeconds * 22050, &gPhraseFrames,
                             &gPhraseRate)) {
          gPhraseReady = true;
          Log.printf("phrase ready: %u frames at %u Hz\n",
                        static_cast<unsigned>(gPhraseFrames),
                        static_cast<unsigned>(gPhraseRate));
        }
        if (gPausedPhrase != nullptr &&
            net::fetchPhrase("/phrase/paused", gPausedPhrase,
                             kPhraseSeconds * 22050, &gPausedFrames,
                             &gPausedRate)) {
          gPausedReady = true;
          Log.printf("paused phrase ready: %u frames\n",
                        static_cast<unsigned>(gPausedFrames));
        }
      }

      // A message from the phone waits here until nothing else is going on.
      char ident[48];
      if (bus::takeAnnounce(ident, sizeof(ident)) && net::startSay(ident)) {
        audio_out::streamBegin(net::replyRate());
        ui::setEmotion(ui::Emotion::kNeutral);
        ui::setState(ui::State::kSpeaking);
        enter(State::kAnnounce, now);
      }
      break;
    }

    case State::kPaused: {
      if (audio_out::busy()) {
        audio_out::poll();
        break;
      }
      // Output still works: a message from the phone is not an input.
      char ident[48];
      if (bus::takeAnnounce(ident, sizeof(ident)) && net::startSay(ident)) {
        audio_out::streamBegin(net::replyRate());
        ui::setState(ui::State::kSpeaking);
        gBackToPaused = true;
        enter(State::kAnnounce, now);
      }
      break;
    }

    case State::kAnnounce: {
      size_t frames = 0;
      if (net::readAudio(gAudioBuf, kAudioFrames, &frames) && frames > 0) {
        audio_out::streamWrite(gAudioBuf, frames);
        ui::setLevel(audio_out::level());
      } else {
        net::endTurn();
        audio_out::streamEnd();
        ui::setLevel(0.0f);
        // Keep the mic open for a moment: a child who answers "ja, gehört"
        // starts a normal turn, and that clears the waiting notice.
        if (gBackToPaused) {
          gBackToPaused = false;
          ui::setState(ui::State::kPaused);
          enter(State::kPaused, now);
          break;
        }
        if (bus::night() && !gNightEnded) {
          // Same rule after an announcement: at night the device goes quiet.
          toIdle(now);
          break;
        }
        startCapture(350, true);  // strict after an announcement too
        gLatchStart = now;
        gFollowUp = true;
        gFollowUps = 0;  // an announcement is a fresh interaction
        ui::setState(ui::State::kLatch);
        ui::setProgress(1.0f);
        enter(State::kLatch, now);
      }
      break;
    }

    case State::kListening: {
      const audio_in::Result result = audio_in::poll();
      ui::setLevel(audio_in::level());
      if ((now - gStateSince) % 500 < 20) {
        Log.printf("listen %lu ms: floor %.0f rms %.0f\n",
                      static_cast<unsigned long>(now - gStateSince),
                      audio_in::noiseFloor(), audio_in::lastRms());
      }
      if (result == audio_in::Result::kDone ||
          result == audio_in::Result::kOverflow) {
        stopCapture();
        const size_t captured = audio_in::sampleCount();
        const size_t total = audio_in::totalSamples();
        // A follow-up reuses the capture that the latch already ran, so the
        // buffer starts before this state did. Print both lengths, never a
        // rate computed from the state timer.
        Log.printf("captured %u samples (%.0f ms of audio), %u left behind\n",
                      static_cast<unsigned>(captured),
                      total * 1000.0 / audio_in::kSampleRate,
                      static_cast<unsigned>(total - captured));
        ui::setState(ui::State::kThinking);
        enter(State::kThinking, now);
      } else if (result == audio_in::Result::kTooShort) {
        Log.println("too short, back to idle");
        toIdle(now);
      }
      break;
    }

    case State::kThinking:
      if (now - gStateSince >= kThinkingMs) {
        if (net::startTurn(audio_in::samples(), audio_in::sampleCount(),
                           audio_in::kSampleRate, gFollowUp)) {
          audio_out::streamBegin(net::replyRate());
          // The service sends the mood in the response header, so the face
          // moves while the first sentence is still being synthesised.
          Log.printf("emotion: %s\n", net::emotion()[0] ? net::emotion()
                                                           : "(none)");
          ui::setEmotion(ui::emotionFromName(net::emotion()));
          ui::setState(ui::State::kSpeaking);
          enter(State::kSpeaking, now);
        } else if (net::aborted()) {
          // Not addressed to the robot: say nothing, show nothing.
          Log.println("turn declined by the model");
          net::endTurn();
          toIdle(now);
        } else {
          Log.println("turn failed");
          net::endTurn();
          ui::setState(ui::State::kError);
          if (gPhraseReady) {
            audio_out::start(gPhrase, gPhraseFrames, gPhraseRate);
          } else {
            // No cached sentence: at least a sound, so the device is not mute.
            audio_out::tone(240, 250, 0.22f);
            audio_out::tone(180, 350, 0.22f);
          }
          enter(State::kError, now);
        }
      }
      break;

    case State::kSpeaking:
      if (gPlaybackDone == 0) {
        size_t frames = 0;
        if (net::readAudio(gAudioBuf, kAudioFrames, &frames) && frames > 0) {
          audio_out::streamWrite(gAudioBuf, frames);
          ui::setLevel(audio_out::level());
        } else {
          net::endTurn();
          audio_out::streamEnd();
          ui::setLevel(0.0f);
          gPlaybackDone = now;
        }
      } else if (now - gPlaybackDone >= kTailMs) {
        if (bus::night() && !gNightEnded) {
          // The child said good night. Nothing may keep listening after that:
          // such a latch once ran on room noise for the rest of the evening.
          toIdle(now);
          break;
        }
        // Stop following up once the hands-free budget is spent, or when the
        // service reports that the last answers made no sense - the signature
        // of a family talking in the next room. The button starts a fresh
        // budget, so the child is never locked out.
        if (gFollowUps >= kMaxFollowUps || net::listenStop()) {
          Log.printf("follow-ups done (%u%s), idle\n",
                        static_cast<unsigned>(gFollowUps),
                        net::listenStop() ? ", listen stop" : "");
          toIdle(now);
          break;
        }
        // The amplifier has stopped but the speaker still rings for up to 1.4 s.
        // The microphone listens from here, so a child answering straight away
        // is heard, but the display keeps the answer's face until the ring has
        // settled. Only then does the 4 s latch begin, so the device never shows
        // "listening" while the ring is still blocking it.
        if (!gTailCapture) {
          startCapture(350, true);  // strict: do not hear the room
          gTailCapture = true;
        }
        audio_in::poll();
        traceSample(now);
        if (audio_in::triggered()) {
          gTailCapture = false;
          gFollowUp = true;
          ++gFollowUps;
          gTraceTrigger = static_cast<int16_t>(gTraceCount);
          ui::setState(ui::State::kListening);
          enter(State::kListening, now);
        } else if (audio_in::settled() ||
                   now - gPlaybackDone >= kTailMs + kTailWaitMs) {
          gTailCapture = false;
          gLatchStart = now;
          gFollowUp = true;
          ui::setState(ui::State::kLatch);
          ui::setProgress(1.0f);
          enter(State::kLatch, now);
          Log.printf("latch: floor %.0f\n", audio_in::noiseFloor());
        }
      }
      break;

    case State::kLatch: {
      const uint32_t elapsed = now - gLatchStart;
      if (elapsed >= kLatchMs) {
        reportLatch("none");
        toIdle(now);
        break;
      }
      ui::setProgress(1.0f - static_cast<float>(elapsed) / kLatchMs);

      audio_in::poll();
      traceSample(now);
      if (elapsed < 1500) {
        if (elapsed % 250 < 20) {
          Log.printf("  latch %4lu ms rms %5.0f\n",
                        static_cast<unsigned long>(elapsed),
                        audio_in::lastRms());
        }
      } else if (elapsed % 500 < 20) {
        Log.printf("latch %lu ms: floor %.0f rms %.0f\n",
                      static_cast<unsigned long>(elapsed), audio_in::noiseFloor(),
                      audio_in::lastRms());
      }
      if (audio_in::triggered()) {
        Log.printf("follow-up detected (floor %.0f, rms %.0f)\n",
                      audio_in::noiseFloor(), audio_in::lastRms());
        gTraceTrigger = static_cast<int16_t>(gTraceCount);
        reportLatch("follow-up");
        ++gFollowUps;
        ui::setState(ui::State::kListening);
        enter(State::kListening, now);
      }
      break;
    }

    case State::kError:
      if (audio_out::busy()) {
        audio_out::poll();
      } else if (now - gStateSince >= kErrorMs) {
        toIdle(now);
      }
      break;
  }

  ui::tick(now);
}

}  // namespace companion
