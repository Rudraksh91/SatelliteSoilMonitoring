/*
  TERRA-CORE AgriSat - ESP32 LoRa FIELD NODE (one per remote zone: valve relay, optional flow sensor, optional emergency stop)

  All decisions that keep the valve safe are in node_core.h and are unit-tested on a computer (tests/test_esp32_node.py):
    - only frames signed with the shared key, for this node, with a newer sequence number can open the valve
    - the node has its OWN timer and an absolute 120 minute limit, whatever the Pi asks
    - dead-man: if no valid frame arrives for 180 s, the node closes the valve by itself (lost link = closed)
    - no flow for ~80 s -> closes (protects the pump); emergency stop -> closes and refuses to open
    - boot state is CLOSED; a crash or reset releases the relay pin (use the pull-down resistor described in hardware/esp32/README.md)

  Libraries:  "LoRa" by Sandeep Mistry.   Board: ESP32 LoRa board or ESP32 DevKit + SX1276 (set the pins in lora_config.h below).
  First start: open the Serial Monitor at 115200 and type
      set node 1                       (zone number of THIS node)
      set key <64 hex characters>      (the same value as AGRISAT_LORA_KEY on the Pi:  openssl rand -hex 32)
      set flow 33 450                  (optional: flow sensor pin and pulses per litre; "set flow 0" = no sensor)
      show
  Without a key the node refuses every command.
  NOT compiled or flashed by the author on real hardware: compile it once in the Arduino IDE and fix any pin or library-version message.
*/
#include <SPI.h>
#include <LoRa.h>
#include <Preferences.h>
#include <esp_task_wdt.h>
#include "node_core.h"
#include "lora_config.h"

// Pins (ESP32 DevKit). GPIO 0, 2, 12, 15 are boot-strapping pins and 6-11 are the flash: not used here.
#define RELAY_PIN       32      // relay module IN (active-high). Put a 10 k resistor from this pin to GND so the relay is OFF while the ESP32 boots.
#define ESTOP_PIN       13      // normally-closed emergency stop to GND (internal pull-up): pressed OR wire cut = HIGH = stop. 0 = not fitted
#define RELAY_ACTIVE_HIGH 1

static Preferences prefs;
static tc::Config cfg;
static volatile uint32_t g_flowPulses = 0;       // counted in the interrupt below
static uint8_t flowPin = 0;
static void IRAM_ATTR flowIsr() { g_flowPulses++; }

struct EspHal : tc::Hal {
  void setRelay(bool on) override { digitalWrite(RELAY_PIN, (on == (bool)RELAY_ACTIVE_HIGH) ? HIGH : LOW); }
  uint32_t flowPulses() override { return g_flowPulses; }
  bool estopPressed() override { return ESTOP_PIN ? digitalRead(ESTOP_PIN) == HIGH : false; }
  void send(const char* frame) override {
    delay(20 + (cfg.nodeId * 37) % 150);                                // nodes answer at slightly different times (shared channel)
    LoRa.idle(); LoRa.beginPacket(); LoRa.print(frame); LoRa.endPacket(); LoRa.receive();
  }
  void saveSeq(uint64_t seq) override { prefs.putULong64("seq", seq); }
};
static EspHal hal;
static tc::Node* node = nullptr;

static size_t unhex(const String& h, uint8_t* out, size_t max) {
  size_t n = h.length() / 2; if (n > max) n = max;
  for (size_t i = 0; i < n; i++) out[i] = (uint8_t)strtoul(h.substring(2 * i, 2 * i + 2).c_str(), nullptr, 16);
  return n;
}

static void loadConfig() {
  cfg.nodeId = prefs.getUChar("node", 0);
  String key = prefs.getString("key", "");
  cfg.keyLen = (key.length() == 64) ? unhex(key, cfg.key, sizeof cfg.key) : 0;
  flowPin = prefs.getUChar("flowpin", 0);
  cfg.hasFlow = flowPin != 0;
  cfg.pulsesPerLitre = prefs.getFloat("ppl", 450.0f);
}

static void startRadio() {
  SPI.begin(LORA_PIN_SCK, LORA_PIN_MISO, LORA_PIN_MOSI, LORA_PIN_SS);
  LoRa.setPins(LORA_PIN_SS, LORA_PIN_RST, LORA_PIN_DIO0);
  if (!LoRa.begin(LORA_FREQUENCY_HZ)) { Serial.println("ERR radio did not start (check wiring and the LORA_PIN_* values)"); return; }
  LoRa.setSpreadingFactor(LORA_SPREADING); LoRa.setSignalBandwidth(LORA_BANDWIDTH_HZ); LoRa.setCodingRate4(LORA_CODING_RATE);
  LoRa.setSyncWord(LORA_SYNC_WORD); LoRa.setTxPower(LORA_TX_POWER_DBM); LoRa.enableCrc(); LoRa.receive();
}

static void startWatchdog() {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t c = { .timeout_ms = 10000, .idle_core_mask = 0, .trigger_panic = true };
  esp_task_wdt_init(&c);
#else
  esp_task_wdt_init(10, true);
#endif
  esp_task_wdt_add(NULL);                                               // a hung program resets the ESP32, which releases the relay
}

static void handleSerial(String s) {
  s.trim();
  if (s.startsWith("set node ")) { prefs.putUChar("node", (uint8_t)s.substring(9).toInt()); Serial.println("saved: restart the node"); }
  else if (s.startsWith("set key ")) { String k = s.substring(8); k.trim(); if (k.length() == 64) { prefs.putString("key", k); Serial.println("key saved: restart the node"); } else Serial.println("ERR the key must be 64 hex characters"); }
  else if (s.startsWith("set flow ")) { int pin = s.substring(9).toInt(); int sp = s.indexOf(' ', 9); prefs.putUChar("flowpin", pin); if (sp > 0) prefs.putFloat("ppl", s.substring(sp + 1).toFloat()); Serial.println("saved: restart the node"); }
  else if (s == "show") { Serial.printf("node %u, key %s, flow pin %u, %.0f pulses/L, valve %s\n", cfg.nodeId, cfg.keyLen ? "set" : "NOT SET (all commands refused)", flowPin, cfg.pulsesPerLitre, node && node->isOpen() ? "OPEN" : "closed"); }
}

void setup() {
  pinMode(RELAY_PIN, OUTPUT); digitalWrite(RELAY_PIN, RELAY_ACTIVE_HIGH ? LOW : HIGH);   // closed FIRST, before anything else can fail
  if (ESTOP_PIN) pinMode(ESTOP_PIN, INPUT_PULLUP);
  Serial.begin(115200);
  prefs.begin("terracore", false);
  uint32_t boots = prefs.getUInt("boots", 0) + 1; prefs.putUInt("boots", boots);
  loadConfig();
  if (flowPin) { pinMode(flowPin, INPUT_PULLDOWN); attachInterrupt(digitalPinToInterrupt(flowPin), flowIsr, RISING); }
  startRadio();
  node = new tc::Node(hal, cfg, prefs.getULong64("seq", 0), boots);
  startWatchdog();
  Serial.printf("TERRA-CORE node %u ready (%s)\n", cfg.nodeId, cfg.keyLen ? "key set" : "NO KEY: commands refused");
}

void loop() {
  esp_task_wdt_reset();
  int size = LoRa.parsePacket();
  if (size > 0) {
    char buf[150]; size_t i = 0;
    while (LoRa.available() && i < sizeof buf - 1) buf[i++] = (char)LoRa.read();
    while (LoRa.available()) LoRa.read();
    buf[i] = 0;
    node->onFrame(buf, millis());
  }
  node->tick(millis());
  if (Serial.available()) handleSerial(Serial.readStringUntil('\n'));
  delay(5);
}
