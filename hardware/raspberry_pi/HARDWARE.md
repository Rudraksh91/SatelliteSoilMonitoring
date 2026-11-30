# Raspberry Pi field controller: hardware design

Built for a Raspberry Pi 3/4/Zero 2 W (any model with the 40-pin header) running the one-file installer. `brain.py` is the controller.

## What the Pi can control
* **Up to three valves wired directly** (one relay channel each), switched **one at a time**.
* an optional **water-flow sensor** (real flow confirmation, dry-pump protection, leak alert)
* an optional **emergency-stop button** and **status LED**
* **more or farther zones over LoRa** through ESP32 nodes (see `hardware/esp32/README.md`)

## Pins (BCM numbers; change them in `/etc/agrisat/agrisat.env`)
| Function | Default pin (physical) | Why this pin |
|---|---|---|
| Relay zone 1 | GPIO23 (16) | the bring-up valve already wired here |
| Relay zone 2 | GPIO24 (18) | pulled DOWN while the Pi boots, so an active-high relay stays off |
| Relay zone 3 | GPIO25 (22) | same |
| Flow sensor (optional) | GPIO16 (36) | pull-down input, interrupt on each pulse |
| E-stop (optional) | GPIO21 (40) | normally-closed contact to GND, internal pull-up |
| Status LED (optional) | GPIO26 (37) | on while any valve is open |
| USB | ESP32 LoRa modem | for remote zones |

## Wiring
```
 Pi GPIO23/24/25 ---- relay board IN1/IN2/IN3     Pi 5 V ---- relay VCC     Pi GND ---- relay GND      (use an ACTIVE-HIGH, opto-isolated board)
 relay NO contacts ---- valve 1/2/3 ---- supply return
 valve supply (12/24 V DC or 24 V AC) ---- FUSE ---- E-stop (NC, in series: the hardware cut-off) ---- relay COM contacts
 DC valves: a flyback diode across each valve coil (cathode to +)

 flow sensor (YF-S201): + to 5 V, - to GND, signal ---- 10 k ----+---- GPIO16        (5 V signal must be divided to 3.3 V:  10 k / 20 k)
                                                              +---- 20 k ---- GND
 E-stop (normally closed) between GPIO21 and GND.  Pressed OR a cut wire = GPIO21 reads HIGH = everything closes, AUTO goes off.
```
**Active-low relay boards** (pin LOW = on) would switch ON while the Pi boots (pins 9-27 are pulled down). Avoid them. If you must, set
`AGRISAT_RELAY_ACTIVE_HIGH=0` **and** add a 4.7 k resistor from each relay input to the relay board's VCC (3.3 V logic: to 3.3 V) so it stays off during boot.

## Safety layers (software)
1. All relays start OFF; `--safe-off` runs after every stop or crash; the service refuses to run any valve while the E-stop is pressed.
2. Only one valve open at a time; a manual open of a second zone is refused.
3. 120 minute maximum per run, 240 minutes per zone per day, 10 minute minimum; an independent thread forces everything off if a relay stays on 122 minutes.
4. Flow sensor fitted: a run counts only while flow is measured; no flow for 80 s closes the valve and blocks that zone for AUTO that day (**dry-pump protection**); water counted while every valve is closed raises a **leak alert**.
5. systemd restarts a hung program (watchdog) and runs `--safe-off` after every stop.

**Software is not a substitute for a hardware cut-off.** Put the E-stop and, ideally, an off-delay timer relay (about 125 min) in the valve supply line.

## Commissioning
1. Disconnect the pump. `sudo agrisat test` opens each zone for 8 s one after another; listen for the clicks.
2. Calibrate the flow sensor: collect 10 litres in a bucket with `agrisat test 60` style runs and set `AGRISAT_FLOW_PULSES_PER_L` (YF-S201 is about 450).
3. Press the E-stop during a manual run: the valve must close and AUTO must switch off.
4. Only then connect the pump and let AUTO run. The Pi starts in MANUAL after every reboot.

## Not done
No range or endurance test, no enclosure drawing, no power budget. Tested only with a fake GPIO (`tests/test_pi_hardware.py`).
