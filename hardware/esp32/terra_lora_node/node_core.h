// TERRA-CORE AgriSat field node: protocol and SAFETY logic, header-only, no Arduino/ESP32 calls (those live in the .ino through `Hal`).
// This is the part that decides whether a valve may be open, so it is unit-tested on a computer (tests/test_esp32_node.py) and
// cross-checked against the Python side (brain.py) frame by frame.
//
// Frame (text, so it is easy to log):  TC1,<P|N>,<node>,<seq>,<cmd>,<a>,<b>,<c>,<d>,<mac16>
//   mac16 = first 16 hex characters of HMAC-SHA256(key, everything before the last comma)
//   Pi -> node  (P)  O a=run seconds | C | H keep-alive | Q status please | X close everything (node 0 = every node)
//   node -> Pi  (N)  S a=1 open/0 closed, b=seconds left, c=decilitres this run (-1 = no sensor), d=flags
//   flags: 1 no flow, 2 emergency stop, 4 dead-man (Pi silent), 8 own timer ran out
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sha256.h"

namespace tc {

struct Hal {                                           // everything the core needs from the outside world
  virtual void setRelay(bool on) = 0;                  // energise / release the valve relay
  virtual uint32_t flowPulses() = 0;                   // cumulative flow-sensor pulses (ignored without a sensor)
  virtual bool estopPressed() = 0;                     // true while the emergency stop is pressed or its wire is cut
  virtual void send(const char* frame) = 0;            // hand a finished frame to the radio
  virtual void saveSeq(uint64_t seq) = 0;              // remember the last accepted command number (survives a reboot)
  virtual ~Hal() {}
};

struct Config {
  uint8_t nodeId = 1;
  uint8_t key[64]; size_t keyLen = 0;                  // shared LoRa key (32 bytes recommended)
  bool hasFlow = false;
  float pulsesPerLitre = 450.0f;
  float minLpm = 1.0f;                                 // below this there is "no flow"
  uint32_t graceMs = 20000;                            // pipe fill time after opening
  uint32_t noFlowMs = 60000;                           // this long without flow (after the grace) -> close
  uint32_t deadmanMs = 180000;                         // no valid frame from the Pi for this long -> close
  uint32_t maxRunMs = 7200000;                         // absolute limit per run: 120 minutes, whatever the Pi asks
  uint32_t statusOpenMs = 10000;                       // status report interval while open
  uint32_t statusIdleMs = 60000;                       // ... and while closed
};

class Node {
 public:
  Node(Hal& hal, const Config& cfg, uint64_t lastSeq, uint32_t bootCount) : hal_(hal), c_(cfg), lastSeq_(lastSeq), txSeq_((uint64_t)bootCount << 20) {
    hal_.setRelay(false);                              // boot state: closed
  }

  bool isOpen() const { return open_; }
  uint8_t flags() const { return flags_; }
  uint64_t lastSeq() const { return lastSeq_; }

  // A line from the radio. Returns true if it was a valid, fresh frame for this node (and was acted on).
  bool onFrame(const char* line, uint32_t now) {
    if (c_.keyLen == 0) return false;                                   // no key provisioned: fail closed, never open
    char buf[160]; size_t n = strlen(line);
    while (n && (line[n-1] == '\n' || line[n-1] == '\r' || line[n-1] == ' ')) n--;
    if (n == 0 || n >= sizeof buf) return false;
    memcpy(buf, line, n); buf[n] = 0;
    char* f[10]; int cnt = 0; f[cnt++] = buf;
    for (size_t i = 0; i < n; i++) if (buf[i] == ',') { buf[i] = 0; if (cnt >= 10) return false; f[cnt++] = buf + i + 1; }
    if (cnt != 10) return false;
    if (strcmp(f[0], "TC1") != 0 || strcmp(f[1], "P") != 0 || strlen(f[4]) != 1 || strlen(f[9]) != 16) return false;
    // MAC over the first nine fields, exactly as Python builds it
    char text[160]; size_t tl = 0;
    for (int i = 0; i < 9; i++) { size_t l = strlen(f[i]); if (tl + l + 1 >= sizeof text) return false; memcpy(text + tl, f[i], l); tl += l; if (i < 8) text[tl++] = ','; }
    uint8_t mac[32]; hmac_sha256(c_.key, c_.keyLen, (const uint8_t*)text, tl, mac);
    char hex[17]; for (int i = 0; i < 8; i++) snprintf(hex + 2*i, 3, "%02x", mac[i]);
    uint8_t diff = 0; for (int i = 0; i < 16; i++) diff |= (uint8_t)(hex[i] ^ f[9][i]);       // constant time
    if (diff) return false;
    uint64_t node, seq; long long a;
    if (!parseU(f[2], node) || !parseU(f[3], seq) || !parseS(f[5], a)) return false;
    long long b, cc, d; if (!parseS(f[6], b) || !parseS(f[7], cc) || !parseS(f[8], d)) return false;
    char cmd = f[4][0];
    if (node != c_.nodeId && !(node == 0 && cmd == 'X')) return false;
    if (seq <= lastSeq_) return false;                                                          // replay or duplicate
    lastSeq_ = seq; lastRx_ = now; haveRx_ = true;
    switch (cmd) {
      case 'O': hal_.saveSeq(lastSeq_); doOpen(a, now); break;
      case 'C': hal_.saveSeq(lastSeq_); doClose(0, now); break;
      case 'X': hal_.saveSeq(lastSeq_); doClose(0, now); break;
      case 'H': break;                                                                          // keep-alive: lastRx_ already updated
      case 'Q': sendStatus(now); break;
      default: return false;
    }
    return true;
  }

  // Call every ~100 ms.
  void tick(uint32_t now) {
    sampleFlow(now);
    if (open_) {
      if (hal_.estopPressed()) doClose(2, now);
      else if (elapsed(now, openedAt_) >= runMs_) doClose(8, now);                              // own timer
      else if (elapsed(now, openedAt_) >= c_.maxRunMs) doClose(8, now);                         // absolute limit
      else if (!haveRx_ || elapsed(now, lastRx_) > c_.deadmanMs) doClose(4, now);               // the Pi went silent
      else if (c_.hasFlow && elapsed(now, openedAt_) > c_.graceMs + c_.noFlowMs) {
        float lpm = flowLpm(c_.noFlowMs);
        if (lpm >= 0 && lpm < c_.minLpm) doClose(1, now);
      }
    }
    uint32_t every = open_ ? c_.statusOpenMs : c_.statusIdleMs;
    if (elapsed(now, lastStatus_) >= every) sendStatus(now);
  }

 private:
  Hal& hal_; Config c_;
  bool open_ = false, haveRx_ = false; uint8_t flags_ = 0;
  uint32_t openedAt_ = 0, runMs_ = 0, lastRx_ = 0, lastStatus_ = 0;
  uint64_t lastSeq_, txSeq_;
  uint32_t pulsesAtOpen_ = 0;
  struct Sample { uint32_t ms; uint32_t pulses; } ring_[96]; int ringN_ = 0, ringHead_ = 0; uint32_t lastSample_ = 0;

  static uint32_t elapsed(uint32_t now, uint32_t then) { return now - then; }                     // wrap-safe
  static bool parseU(const char* s, uint64_t& v) { if (!*s || strlen(s) > 20) return false; char* e; for (const char* p = s; *p; p++) if (*p < '0' || *p > '9') return false; v = strtoull(s, &e, 10); return *e == 0; }
  static bool parseS(const char* s, long long& v) { if (!*s || strlen(s) > 12) return false; char* e; v = strtoll(s, &e, 10); return *e == 0; }

  void doOpen(long long secs, uint32_t now) {
    if (hal_.estopPressed()) { flags_ |= 2; sendStatus(now); return; }
    if (secs < 1) secs = 1;
    uint64_t ms = (uint64_t)secs * 1000ULL; if (ms > c_.maxRunMs) ms = c_.maxRunMs;
    if (!open_) {
      open_ = true; openedAt_ = now; pulsesAtOpen_ = hal_.flowPulses(); flags_ = 0; ringN_ = 0; ringHead_ = 0;
      hal_.setRelay(true);
    }
    runMs_ = (uint32_t)ms;                                                                      // a retry only restates the limit
    sendStatus(now);
  }
  void doClose(uint8_t why, uint32_t now) {
    bool was = open_;
    open_ = false; hal_.setRelay(false);
    if (was) flags_ = why;                                                                      // remember why it closed
    sendStatus(now);
  }
  void sampleFlow(uint32_t now) {
    if (!c_.hasFlow || now - lastSample_ < 1000) return;
    lastSample_ = now;
    ring_[ringHead_] = {now, hal_.flowPulses()}; ringHead_ = (ringHead_ + 1) % 96; if (ringN_ < 96) ringN_++;
  }
  float flowLpm(uint32_t windowMs) {                                                            // -1 = not enough data yet
    if (ringN_ < 2) return -1;
    int newest = (ringHead_ + 95) % 96; Sample s1 = ring_[newest]; Sample s0 = s1; bool found = false;
    for (int i = 0; i < ringN_; i++) { Sample s = ring_[(newest - i + 96) % 96]; if (s1.ms - s.ms <= windowMs) { s0 = s; found = true; } else break; }
    if (!found || s1.ms - s0.ms < 3000) return -1;
    return ((float)(s1.pulses - s0.pulses) / c_.pulsesPerLitre) / ((float)(s1.ms - s0.ms) / 60000.0f);
  }
  void sendStatus(uint32_t now) {
    lastStatus_ = now;
    long left = open_ ? (long)((runMs_ - elapsed(now, openedAt_)) / 1000) : 0; if (left < 0) left = 0;
    long dl = c_.hasFlow ? (long)(((float)(hal_.flowPulses() - pulsesAtOpen_) / c_.pulsesPerLitre) * 10.0f) : -1;
    char text[120];
    snprintf(text, sizeof text, "TC1,N,%u,%llu,S,%d,%ld,%ld,%u", (unsigned)c_.nodeId, (unsigned long long)(++txSeq_), open_ ? 1 : 0, left, dl, (unsigned)flags_);
    uint8_t mac[32]; hmac_sha256(c_.key, c_.keyLen, (const uint8_t*)text, strlen(text), mac);
    char frame[160]; size_t l = strlen(text); memcpy(frame, text, l); frame[l++] = ',';
    for (int i = 0; i < 8; i++) { snprintf(frame + l, 3, "%02x", mac[i]); l += 2; }
    frame[l] = 0; hal_.send(frame);
  }
};

}  // namespace tc
