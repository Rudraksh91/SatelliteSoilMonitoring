/*
  TERRA-CORE AgriSat - ESP32 LoRa MODEM (plugs into the Raspberry Pi's USB port)

  A dumb, safe radio bridge. It does no crypto and makes no decisions: the Pi signs every frame (brain.py) and the field nodes check
  them. Serial, 115200 baud, one line per message:
      Pi -> modem   TX <frame>                        send a frame over LoRa
      modem -> Pi   RX <rssi> <snr> <frame>           a frame heard over LoRa (only frames that start with "TC1,")
      modem -> Pi   READY terra-lora-modem <freq>     once, at boot
      modem -> Pi   ERR <reason>

  Libraries (Arduino IDE > Library Manager):  "LoRa" by Sandeep Mistry.   Board: your ESP32 LoRa board (TTGO LoRa32 / Heltec WiFi LoRa 32).
  NOT compiled or flashed by the author on real hardware: compile it once in the Arduino IDE and fix any pin or library-version message.
*/
#include <SPI.h>
#include <LoRa.h>
#include "lora_config.h"

static const size_t MAX_FRAME = 140;
static const uint32_t MIN_TX_GAP_MS = 150;       // one frame at a time, with a short pause (half-duplex radio)
static uint32_t lastTx = 0;
static char line[200]; static size_t lineLen = 0;

static void startRadio() {
  SPI.begin(LORA_PIN_SCK, LORA_PIN_MISO, LORA_PIN_MOSI, LORA_PIN_SS);
  LoRa.setPins(LORA_PIN_SS, LORA_PIN_RST, LORA_PIN_DIO0);
  if (!LoRa.begin(LORA_FREQUENCY_HZ)) { Serial.println("ERR radio did not start (check wiring and LORA_PIN_* in lora_config.h)"); return; }
  LoRa.setSpreadingFactor(LORA_SPREADING);
  LoRa.setSignalBandwidth(LORA_BANDWIDTH_HZ);
  LoRa.setCodingRate4(LORA_CODING_RATE);
  LoRa.setSyncWord(LORA_SYNC_WORD);
  LoRa.setTxPower(LORA_TX_POWER_DBM);
  LoRa.enableCrc();
  LoRa.receive();
  Serial.print("READY terra-lora-modem "); Serial.println((double)LORA_FREQUENCY_HZ / 1e6, 3);
}

static void handleLine(const char* s) {
  if (strncmp(s, "TX ", 3) != 0) { Serial.println("ERR unknown command"); return; }
  const char* frame = s + 3; size_t n = strlen(frame);
  if (n == 0 || n > MAX_FRAME || strncmp(frame, "TC1,", 4) != 0) { Serial.println("ERR bad frame"); return; }
  uint32_t wait = millis() - lastTx; if (wait < MIN_TX_GAP_MS) delay(MIN_TX_GAP_MS - wait);
  LoRa.idle();
  LoRa.beginPacket(); LoRa.print(frame); LoRa.endPacket();          // blocks until the frame is on the air
  lastTx = millis();
  LoRa.receive();
  digitalWrite(STATUS_LED_PIN, HIGH); delay(5); digitalWrite(STATUS_LED_PIN, LOW);
}

void setup() {
  pinMode(STATUS_LED_PIN, OUTPUT);
  Serial.begin(115200);
  delay(300);
  startRadio();
}

void loop() {
  int size = LoRa.parsePacket();
  if (size > 0) {
    char buf[MAX_FRAME + 1]; size_t i = 0;
    while (LoRa.available() && i < MAX_FRAME) buf[i++] = (char)LoRa.read();
    while (LoRa.available()) LoRa.read();                              // drop anything longer than a frame
    buf[i] = 0;
    if (strncmp(buf, "TC1,", 4) == 0 && !strchr(buf, '\n') && !strchr(buf, '\r')) {
      Serial.print("RX "); Serial.print(LoRa.packetRssi()); Serial.print(' '); Serial.print(LoRa.packetSnr(), 1); Serial.print(' '); Serial.println(buf);
    }
  }
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') { if (lineLen) { line[lineLen] = 0; handleLine(line); lineLen = 0; } }
    else if (lineLen < sizeof line - 1) line[lineLen++] = c;
    else lineLen = 0;                                                    // too long: throw it away
  }
}
