// Radio settings. The modem and EVERY field node must use identical values (frequency, spreading factor, bandwidth, sync word).
#pragma once

// Frequency in Hz. India: 865-867 MHz is the licence-free band for low-power devices; 866.0 MHz is used here. 433 MHz and 868/915 MHz are
// NOT necessarily allowed where you are: check your country's rules before changing it.
#define LORA_FREQUENCY_HZ   866000000L
#define LORA_SPREADING      9          // 7 (fast, short range) ... 12 (slow, longest range). 9 is a good balance for several km
#define LORA_BANDWIDTH_HZ   125000L
#define LORA_CODING_RATE    5          // 4/5
#define LORA_SYNC_WORD      0x12       // private network (LoRaWAN uses 0x34)
#define LORA_TX_POWER_DBM   17

// Pins for a TTGO LoRa32 / Heltec WiFi LoRa 32 (SX1276). For a plain ESP32 DevKit + SX1276 module change them to your wiring.
#define LORA_PIN_SCK   5
#define LORA_PIN_MISO  19
#define LORA_PIN_MOSI  27
#define LORA_PIN_SS    18
#define LORA_PIN_RST   14
#define LORA_PIN_DIO0  26
#define STATUS_LED_PIN 25              // board LED (TTGO: 25, Heltec: 25)
