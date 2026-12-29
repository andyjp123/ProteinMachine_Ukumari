#pragma once
#include <Arduino.h>
extern long hxRaw;
extern bool hxReady;
class HX711 {
  public:
  void begin(byte, byte) {}
  bool is_ready() {
    return hxReady;
  }
  long read() {
    return hxRaw;
  }
};
