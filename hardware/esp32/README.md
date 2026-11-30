# ESP32 + LoRa: long-range link for TERRA-CORE AgriSat

The Raspberry Pi stays the **brain** (daily decision, schedules, signed dashboard commands, safety rules). When a field is too far for a
cable, its valve is switched by an **ESP32 LoRa field node**, and the Pi reaches it through an **ESP32 LoRa modem** plugged into its USB port.

```
                       internet (daily decision, dashboard, farmer app)
                                      |
   +---------------------+   USB   +--------------------+         LoRa 866 MHz          +------------------------+
   | Raspberry Pi        |--------| ESP32 LoRa modem   |~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~| ESP32 field node       |--> relay --> valve
   | brain.py            | serial | terra_lora_modem   |   several km, line of sight  | terra_lora_node        |<-- flow sensor
   +---------------------+        +--------------------+                              | (one per remote zone)  |<-- E-stop button
        |  GPIO relays for zones that ARE near the Pi                                  +------------------------+
```

**Pi at home, every valve in a field (ALL zones remote):** set `AGRISAT_LORA_ZONES=1,2,3` and `AGRISAT_VALVE_PINS=` (empty); each field gets its own node (one node = one valve). `sudo agrisat test` then reaches every node and prints the signal level.

You can mix both: zones close to the Pi use its own relays (`HARDWARE.md` in `../raspberry_pi/`), far zones use nodes
(`AGRISAT_LORA_ZONES=2,3`). Only **one valve is open at a time** across all of them.

## What each part is responsible for
| Part | Job | Safety it enforces itself |
|---|---|---|
| Pi (`brain.py`) | decisions, schedule, signs every frame, retries, keeps a keep-alive going | caps (120 min per run, 240 min per day), interlock, E-stop, no-flow, leak alert |
| Modem (`terra_lora_modem`) | forwards lines between USB and the radio | does nothing else: no keys, no decisions |
| Node (`terra_lora_node`) | switches ONE valve | only signed, fresh, in-sequence frames; **its own timer and 120 min limit**; **dead-man: no valid frame for 180 s = valve closes**; no-flow close; E-stop; boot state closed |

If the radio link is lost, a remote valve **closes by itself** within three minutes. That rule lives in the node, not in the Pi.

## Parts (per node)
* ESP32 LoRa board (TTGO LoRa32 or Heltec WiFi LoRa 32, 868/915 MHz variant works at 866 MHz with the right antenna) **or** ESP32 DevKit + SX1276/SX1278 module
* relay module that is **active-high**, with a 12/24 V DC or 24 V AC solenoid valve rated for your pipe pressure; a fuse and a flyback diode for DC valves
* optional: water-flow sensor (YF-S201 or similar), an emergency-stop button (normally closed), 12 V supply or solar panel + battery
* an antenna for the right band and **one for the modem too** (never transmit without an antenna)

The modem needs one more ESP32 LoRa board and a USB cable to the Pi.

## Wiring a node (ESP32 DevKit pins; change them in the sketch if you differ)
```
 ESP32 GPIO32 ----+---- relay module IN        10 k resistor from GPIO32 to GND  (keeps the relay OFF while the ESP32 boots or resets)
                  +---/\/\/---- GND
 ESP32 GPIO13 ---- E-stop (normally-closed contact) ---- GND         (pressed OR wire cut = stop; internal pull-up is used)
 ESP32 GPIO33 ---- flow sensor signal (through a 10k/20k divider if the sensor is 5 V), sensor + to 5 V, - to GND
 SX1276: SCK 5, MISO 19, MOSI 27, NSS 18, RST 14, DIO0 26 (TTGO/Heltec board pins; edit lora_config.h for a bare module)
 valve supply ---- fuse ---- E-stop (also in this line, see below) ---- relay contact ---- valve ---- supply return
```
**Hardware cut-off (strongly recommended):** put the E-stop, and ideally an off-the-shelf *cycle / off-delay timer relay* set to about 125 minutes,
in series with the valve supply. Then even a firmware fault cannot leave the valve powered for ever.

## Flashing (Arduino IDE)
1. Install "ESP32 by Espressif" in the Board Manager and the library **LoRa by Sandeep Mistry**.
2. **Modem:** open `terra_lora_modem/terra_lora_modem.ino`, check `lora_config.h` (frequency, pins), upload.
3. **Node:** open `terra_lora_node/terra_lora_node.ino`, upload, then open the Serial Monitor (115200) and type:
   `set node 2`, `set key <the key>`, optionally `set flow 33 450`, then `show`. Get the key from the Pi with `sudo agrisat lora-key`.
4. On the Pi: set `AGRISAT_LORA_ZONES=2` (and the key) with `sudo agrisat edit`, plug in the modem, `sudo agrisat restart`.
5. Commissioning: `sudo agrisat test` opens each zone for a few seconds and reports the flow; listen for the click at the far valve.

## Radio notes
* **India:** 865-867 MHz is the licence-free band for low-power devices; the default is 866.0 MHz. 433 MHz and 868/915 MHz may not be allowed where you are. Check your country's rules before changing `LORA_FREQUENCY_HZ`.
* Spreading factor 9 / 125 kHz is a balance: raise it (up to 12) for more range and slower frames; lower it for faster frames.
* Range depends on height and clear line of sight far more than on power: put the modem antenna high and outdoors if you can.
* Frames are short (about 70 characters) and signed with HMAC-SHA256 (64-bit tag) and a rising sequence number, so a captured frame cannot be replayed. **They are not encrypted**: someone listening can see which zone is open.

## What has and has not been tested
* **Tested on a computer:** the node's logic (`node_core.h`, real C++) against the Python side, frame by frame, including all safety rules, forged and replayed frames and 1500 random garbage lines (`tests/test_esp32_node.py`); the Pi side with a fake modem (`tests/test_lora_link.py`).
* **Syntax-checked only:** the two `.ino` sketches against stand-ins for the Arduino API (`tests/test_esp32_sketches.py`).
* **Never run on real ESP32 boards, a real LoRa radio or a real valve.** Compile and test on the bench with the valve disconnected first.
* Not done: range test, solar/battery sizing, over-the-air firmware updates (flash by USB; do not add unsigned OTA).
