#pragma once
#include "Arduino.h"
struct Preferences {
  bool begin(const char*, bool) { return true; }
  uint8_t getUChar(const char*, uint8_t d) { return d; } void putUChar(const char*, uint8_t) {}
  uint32_t getUInt(const char*, uint32_t d) { return d; } void putUInt(const char*, uint32_t) {}
  uint64_t getULong64(const char*, uint64_t d) { return d; } void putULong64(const char*, uint64_t) {}
  float getFloat(const char*, float d) { return d; } void putFloat(const char*, float) {}
  String getString(const char*, const char* d) { return String(d); } void putString(const char*, const String&) {}
};
