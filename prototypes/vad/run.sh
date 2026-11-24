#!/usr/bin/env bash
# Builds the simulator against a given audio_in source and runs it.
#   ./run.sh before [runs] [followGuardMs]   audio_in_before.cpp (HEAD)
#   ./run.sh now    [runs] [followGuardMs]   src/app/audio_in.cpp
set -euo pipefail
cd "$(dirname "$0")"
which=${1:-now}
src=../../src/app/audio_in.cpp
[ "$which" = before ] && src=audio_in_before.cpp
mkdir -p out
c++ -std=c++17 -O2 -Wall -Wno-unused-function -I mock -I ../../src/app \
  sim.cpp "$src" -o "out/sim_$which"
"out/sim_$which" "${2:-100}" "${3:-350}" ${4:-}
