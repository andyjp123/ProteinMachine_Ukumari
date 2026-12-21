#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
for verified in 0 1; do
  g++ -std=c++11 -Wall -Wextra -Wno-unused-parameter -pedantic -I. -DUKUMARI_PINOUT_VERIFICADO=$verified test_mega.cpp -o "$d/test"
  "$d/test"
done
