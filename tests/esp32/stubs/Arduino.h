// Minimal stand-ins for the Arduino-ESP32 API, ONLY so the sketches can be syntax-checked on a computer. Not the real library.
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#define IRAM_ATTR
#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define INPUT 0
#define INPUT_PULLUP 2
#define INPUT_PULLDOWN 3
#define RISING 1
inline void pinMode(int, int) {}
inline void digitalWrite(int, int) {}
inline int digitalRead(int) { return 0; }
inline void delay(unsigned long) {}
inline unsigned long millis() { return 0; }
inline int digitalPinToInterrupt(int p) { return p; }
inline void attachInterrupt(int, void (*)(), int) {}
class String {
  std::string s;
 public:
  String() {} String(const char* c) : s(c) {} String(const std::string& x) : s(x) {}
  size_t length() const { return s.size(); } const char* c_str() const { return s.c_str(); }
  String substring(unsigned a, unsigned b = 0xffffffff) const { return String(s.substr(a, b == 0xffffffff ? std::string::npos : b - a)); }
  bool startsWith(const char* p) const { return s.rfind(p, 0) == 0; } void trim() {}
  long toInt() const { return atol(s.c_str()); } float toFloat() const { return (float)atof(s.c_str()); }
  int indexOf(char c, unsigned from = 0) const { size_t i = s.find(c, from); return i == std::string::npos ? -1 : (int)i; }
  bool operator==(const char* o) const { return s == o; }
};
struct SerialClass {
  void begin(long) {} int available() { return 0; } int read() { return -1; }
  void print(const char*) {} void print(int) {} void print(unsigned) {} void print(long) {} void print(char) {} void print(double, int = 2) {}
  void println(const char*) {} void println(double, int) {} void println(int) {}
  String readStringUntil(char) { return String(); }
  int printf(const char*, ...) __attribute__((format(printf, 2, 3))) { return 0; }
};
static SerialClass Serial;
