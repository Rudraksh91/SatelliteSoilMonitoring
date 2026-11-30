# Old ESP32 sketches (retired)

These four sketches belong to the first, sensor-based design (a Raspberry Pi Pico sensor hub, an unauthenticated LoRa hub and nodes,
a WebSocket dashboard on the local network). They are kept only for reference and are **not** used any more:

* the commands were not authenticated, so anyone with a LoRa radio could open a valve,
* the valves had no run-time limit of their own,
* they do not match the current protocol in `brain.py`.

Use the new firmware instead: `../terra_lora_modem/` and `../terra_lora_node/` (see `../README.md`).
