#pragma once
#include "Arduino.h"
struct LoRaClass {
  void setPins(int, int, int) {} int begin(long) { return 1; }
  void setSpreadingFactor(int) {} void setSignalBandwidth(long) {} void setCodingRate4(int) {} void setSyncWord(int) {} void setTxPower(int) {} void enableCrc() {}
  void receive() {} void idle() {} int beginPacket() { return 1; } int endPacket() { return 1; }
  size_t print(const char*) { return 0; } int parsePacket() { return 0; } int available() { return 0; } int read() { return 0; }
  int packetRssi() { return 0; } float packetSnr() { return 0; }
};
static LoRaClass LoRa;
