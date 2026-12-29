#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <string>
#include <sstream>
#include <iomanip>
#include <deque>
#include <vector>
#include <algorithm>
using byte = uint8_t;
#define HIGH 1
#define LOW 0
#define INPUT_PULLUP 2
#define OUTPUT 1
struct __FlashStringHelper;
#define F(x) reinterpret_cast<const __FlashStringHelper *>(x)
extern uint32_t msNow, usNow;
extern int pins[70], pwmPins[70], pinModeValues[70];
extern uint32_t pulseCounts[70];
extern void(* pinWatcher)();
inline uint32_t millis() {
  return msNow;
}
inline uint32_t micros() {
  return usNow;
}
inline void pinMode(byte p, byte m) {
  pinModeValues[p] = m;
}
inline void digitalWrite(byte p, byte v) {
  if (v == HIGH && pins[p] == LOW) pulseCounts[p]++;
  pins[p] = v;
  if (pinWatcher) pinWatcher();
}
inline int digitalRead(byte p) {
  return pins[p];
}
inline void analogWrite(byte p, int v) {
  pwmPins[p] = v;
  pins[p] = v ? HIGH : LOW;
  if (pinWatcher) pinWatcher();
}
inline void delayMicroseconds(unsigned int us) {
  usNow += us;
}
template < typename T > T constrain(T a, T l, T h) {
  return std::max(l, std::min(a, h));
}
class SerialMock {
  public:
  std::string log;
  std::deque < char > rx;
  void begin(unsigned long) {}
  int available() {
    return rx.size();
  }
  int read() {
    if (rx.empty()) return -1;
    char c = rx.front();
    rx.pop_front();
    return c;
  }
  void print(const __FlashStringHelper * s) {
    log += reinterpret_cast < const char * > (s);
  }
  void print(const char * s) {
    log += s;
  }
  void print(char c) {
    log += c;
  }
  void print(unsigned char v) {
    log += std::to_string((int) v);
  }
  template < class T > void print(T v) {
    std::ostringstream o;
    o << v;
    log += o.str();
  }
  void print(float v, int digits) {
    std::ostringstream o;
    o << std::fixed << std::setprecision(digits) << v;
    log += o.str();
  }
  void println() {
    log += '\n';
  }
  template < class T > void println(T v) {
    print(v);
    println();
  }
  void println(float v, int digits) {
    print(v, digits);
    println();
  }
  void send(const char * s) {
    for (; * s; s++) rx.push_back(* s);
    rx.push_back('\n');
  }
};
extern SerialMock Serial;
