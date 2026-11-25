// Drives the real audio_in.cpp on the host with a synthetic microphone.
//
// The room model comes from the serial logs of 2026-11-24: frame rms of a
// "silent" desk is log-normal around ~100 with bursts to 300-400, the reply's
// tail rings at rms 900-1200 and decays within about a second, speech is
// 300-900 in syllables with short gaps.
//
//   build: see run.sh        usage: sim [runs]

#include <math.h>
#include <stdio.h>
#include <string.h>

#include <algorithm>
#include <random>
#include <vector>

#include <driver/i2s_std.h>

#include "audio_in.h"

namespace {

struct Scenario {
  const char* name;
  uint32_t guardMs;
  bool strict;       // follow-up latch (true) or button press (false)
  float ambMedian;   // background rms, log-normal
  float ambSigma;
  float tail0;       // tail rms at capture start, 0 = none
  float tailTau;     // seconds
  float speechStart; // seconds after capture start; <0 = nobody speaks
  float speechDur;
  float speechLevel;
  float pauseAt;     // optional mid-sentence pause
  float pauseLen;
};

// Guard for follow-ups is a parameter: companion.cpp decides.
std::vector<Scenario> scenarios(uint32_t followGuard) {
  return {
      // name                      guard strict amb  sig  tail0 tau  start dur  lvl  pAt pLen
      {"button, quiet room",        600, false,  30, 0.5,    0, 0.0, 1.0f, 2.5f, 500, 0, 0},
      {"button, noisy room",        600, false, 100, 0.55,   0, 0.0, 1.0f, 2.5f, 500, 0, 0},
      {"button, very noisy",        600, false, 150, 0.55,   0, 0.0, 1.0f, 2.5f, 600, 0, 0},
      {"button, soft voice, noisy", 600, false, 100, 0.55,   0, 0.0, 1.0f, 2.5f, 260, 0, 0},
      {"button, pause 0.9 s",       600, false,  60, 0.5,    0, 0.0, 1.0f, 4.0f, 500, 2.0f, 0.9f},
      {"button, long 12 s, room 100", 600, false, 100, 0.55, 0, 0.0, 1.0f, 12.0f, 450, 0, 0},
      {"button, long 12 s, room 140", 600, false, 140, 0.55, 0, 0.0, 1.0f, 12.0f, 500, 0, 0},
      // The feedback tone and the amplifier's ring: rms ~800 decaying over ~0.4 s.
      {"button, ring 0.6 s, room 100", 600, false, 100, 0.55, 800, 0.25f, 1.0f, 2.5f, 450, 0, 0},
      {"button, nobody speaks",     600, false, 100, 0.55,   0, 0.0, -1.0f, 0, 0, 0, 0},
      {"follow-up, answer 1.6 s",   followGuard, true, 100, 0.55, 1250, 0.45, 1.6f, 2.5f, 500, 0, 0},
      {"follow-up, quick \"ja\"",   followGuard, true, 100, 0.55, 1250, 0.45, 1.1f, 0.6f, 500, 0, 0},
      {"follow-up, quiet room",     followGuard, true,  30, 0.5,  1250, 0.45, 1.6f, 2.5f, 500, 0, 0},
      {"follow-up, soft, noisy",    followGuard, true, 100, 0.55, 1250, 0.45, 1.8f, 2.5f, 300, 0, 0},
      {"follow-up, silent child",   followGuard, true, 100, 0.55, 1250, 0.45, -1.0f, 0, 0, 0, 0},
      {"follow-up, silent, quiet",  followGuard, true,  30, 0.5,  1250, 0.45, -1.0f, 0, 0, 0, 0},
      {"follow-up, slow tail",      followGuard, true, 100, 0.55, 1250, 1.00, -1.0f, 0, 0, 0, 0},
      // Measured on the device: the reply's tail is rms 850 at 0.25 s, 610 at
      // 1.0 s, 250 at 1.3 s, 140 at 2.0 s. The child answers during that tail.
      // The device log of 2026-11-25: ring 1668 at the start, quiet after 1.4 s.
      {"latch, child at 0.3 s, ring 1600", followGuard, true, 25, 0.5, 1600, 0.5f, 0.3f, 2.0f, 400, 0, 0},
      {"latch, child at 0.8 s, ring 1600", followGuard, true, 25, 0.5, 1600, 0.5f, 0.8f, 2.0f, 400, 0, 0},
      {"latch, child at 0.8 s",     followGuard, true, 60, 0.5, 900, 0.8f, 0.8f, 2.0f, 450, 0, 0},
      {"latch, child at 1.2 s",     followGuard, true, 60, 0.5, 900, 0.8f, 1.2f, 2.0f, 400, 0, 0},
      {"latch, child at 2.5 s",     followGuard, true, 60, 0.5, 900, 0.8f, 2.5f, 2.0f, 400, 0, 0},
      {"latch, soft child at 1.2 s", followGuard, true, 60, 0.5, 900, 0.8f, 1.2f, 2.0f, 260, 0, 0},
      {"latch, child 250 rms", followGuard, true, 60, 0.5, 900, 0.8f, 1.2f, 2.0f, 250, 0, 0},
      {"latch, child 200 rms, room 100", followGuard, true, 100, 0.55, 900, 0.8f, 1.2f, 2.0f, 200, 0, 0},
  };
}

struct Mic {
  const Scenario* s;
  std::mt19937 rng;
  std::normal_distribution<float> n{0.0f, 1.0f};
  uint64_t samples = 0;
  float logBg = 0.0f;
  float syllableUntil = 0.0f;
  float syllableAmp = 0.0f;
  bool inGap = false;

  float t() const { return samples / 16000.0f; }

  float level(float time) {
    const Scenario& c = *s;
    float power = 0.0f;
    // background: AR(1) in the log domain, so bursts come in clumps
    logBg = 0.5f * logBg + sqrtf(1.0f - 0.25f) * c.ambSigma * n(rng);
    const float bg = c.ambMedian * expf(logBg);
    power += bg * bg;
    if (c.tail0 > 0.0f) {
      const float tail = c.tail0 * expf(-time / c.tailTau) * expf(0.2f * n(rng));
      power += tail * tail;
    }
    if (c.speechStart >= 0.0f && time >= c.speechStart &&
        time < c.speechStart + c.speechDur) {
      const bool paused = c.pauseLen > 0 && time >= c.pauseAt &&
                          time < c.pauseAt + c.pauseLen;
      if (time >= syllableUntil) {
        inGap = !inGap;
        syllableUntil = time + (inGap ? 0.04f + 0.10f * fabsf(n(rng))
                                      : 0.12f + 0.12f * fabsf(n(rng)));
        syllableAmp = c.speechLevel * expf(0.35f * n(rng));
      }
      float sp = paused ? 0.0f : (inGap ? 0.10f * syllableAmp : syllableAmp);
      power += sp * sp;
    }
    return sqrtf(power);
  }

  void fill(int32_t* raw, size_t frames) {
    // one rms per 20 ms frame, white noise at that rms
    const float rms = level(t());
    for (size_t i = 0; i < frames; ++i) {
      float x = rms * n(rng);
      x = std::max(-32000.0f, std::min(32000.0f, x));
      raw[i * 2] = static_cast<int32_t>(static_cast<int16_t>(x)) << 16;
      raw[i * 2 + 1] = 0;
      ++samples;
    }
  }
};

struct Outcome {
  float firstTrigger = -1.0f;
  bool triggered = false;
  audio_in::Result result = audio_in::Result::kRecording;
  float endT = 0.0f;
  bool idleNoTrigger = false;
};

Outcome run(const Scenario& s, unsigned seed) {
  Mic mic;
  mic.s = &s;
  mic.rng.seed(seed);
  g_mic = [&](int32_t* raw, size_t frames) { mic.fill(raw, frames); };

  Outcome o;
  audio_in::startCapture(s.guardMs, s.strict);
  const uint32_t latchFrames = 4000 / 20;  // kLatchMs
  if (s.strict) {
    uint32_t n = 0;
    while (n < latchFrames && !audio_in::triggered()) {
      audio_in::poll();
      ++n;
    }
    if (!audio_in::triggered()) {
      o.idleNoTrigger = true;
      o.endT = mic.t();
      return o;
    }
  }
  audio_in::Result r;
  do {
    r = audio_in::poll();
    if (o.firstTrigger < 0 && audio_in::triggered()) o.firstTrigger = mic.t();
  } while (r == audio_in::Result::kRecording);
  o.triggered = audio_in::triggered();
  o.result = r;
  o.endT = mic.t();
  return o;
}

}  // namespace

// Grid: room level x voice level, button and follow-up, failures in percent
// (hang = ran to a cap, cut = ended inside the speech, miss = never triggered).
int sweep(int runs) {
  const float rooms[] = {20, 40, 70, 100, 140, 200};
  const float voices[] = {250, 400, 700, 1200};
  for (int follow = 0; follow < 2; ++follow) {
    printf("\n%s: rows = room median rms, columns = voice rms; cell = hang/cut/miss %%\n",
           follow ? "FOLLOW-UP" : "BUTTON");
    printf("%8s", "");
    for (float v : voices) printf("%14.0f", v);
    printf("\n");
    for (float r : rooms) {
      printf("%8.0f", r);
      for (float v : voices) {
        Scenario s = {"sweep", follow ? 350u : 600u, follow != 0, r, 0.55f,
                      follow ? 1250.0f : 0.0f, 0.45f, follow ? 1.8f : 1.0f,
                      2.5f, v, 0, 0};
        for (int w = 0; w < 4; ++w) run(s, 900 + w);
        int hang = 0, cut = 0, miss = 0;
        const float end = s.speechStart + s.speechDur;
        for (int i = 0; i < runs; ++i) {
          const Outcome o = run(s, 3000 + i);
          if (!o.triggered) ++miss;
          else if (o.result == audio_in::Result::kOverflow || o.endT > end + 6.0f) ++hang;
          else if (o.endT < end - 0.05f) ++cut;
        }
        printf("  %3d/%3d/%3d  ", hang * 100 / runs, cut * 100 / runs, miss * 100 / runs);
      }
      printf("\n");
    }
  }
  return 0;
}

int main(int argc, char** argv) {
  if (argc > 3 && !strcmp(argv[3], "sweep")) {
    audio_in::begin();
    return sweep(argc > 1 ? atoi(argv[1]) : 60);
  }
  const int runs = argc > 1 ? atoi(argv[1]) : 100;
  const uint32_t followGuard = argc > 2 ? static_cast<uint32_t>(atoi(argv[2])) : 350;
  audio_in::begin();
  printf("%-28s %5s %6s %6s %6s %6s  %s\n", "scenario", "pass", "hang", "cut",
         "miss", "false", "latency s (median / p90)");
  int worst = 0;
  for (const Scenario& s : scenarios(followGuard)) {
    int pass = 0, hang = 0, cut = 0, miss = 0, falseTrig = 0;
    std::vector<float> latency;
    // The device keeps what it learned about the room between turns: let it
    // learn this scenario's room before counting.
    for (int w = 0; w < 4; ++w) run(s, 500 + w);
    const bool speaks = s.speechStart >= 0.0f;
    const float speechEnd = s.speechStart + s.speechDur;
    for (int i = 0; i < runs; ++i) {
      const Outcome o = run(s, 1000 + i);
      if (!speaks) {
        // Nobody speaks: the right outcome is "no turn" (idle, too short), or at
        // worst a short false turn. A turn that runs to the cap is a hang.
        if (o.idleNoTrigger || o.result == audio_in::Result::kTooShort) {
          ++pass;
        } else if (o.result == audio_in::Result::kOverflow || o.endT > 12.0f) {
          ++hang;
          ++falseTrig;
        } else {
          ++falseTrig;
          if (o.endT < 8.0f) ++pass;
        }
        continue;
      }
      if (!o.triggered) {
        ++miss;
        continue;
      }
      if (o.result == audio_in::Result::kOverflow || o.endT > speechEnd + 6.0f) {
        ++hang;
        continue;
      }
      if (o.endT < speechEnd - 0.05f) {
        ++cut;
        if (getenv("SIM_DEBUG") && cut <= 3)
          fprintf(stderr, "  cut: first trigger %.2f s, end %.2f s, speech %.2f-%.2f\n",
                  o.firstTrigger, o.endT, s.speechStart, speechEnd);
        continue;
      }
      latency.push_back(o.endT - speechEnd);
      ++pass;
    }
    std::sort(latency.begin(), latency.end());
    char lat[64] = "-";
    if (!latency.empty()) {
      snprintf(lat, sizeof(lat), "%.1f / %.1f", latency[latency.size() / 2],
               latency[latency.size() * 9 / 10]);
    }
    printf("%-28s %4d%% %5d%% %5d%% %5d%% %5d%%  %s\n", s.name, pass * 100 / runs,
           hang * 100 / runs, cut * 100 / runs, miss * 100 / runs,
           falseTrig * 100 / runs, lat);
    if (pass * 100 / runs < 90) ++worst;
  }
  printf("scenarios below 90%% pass: %d\n", worst);
  return worst == 0 ? 0 : 1;
}
