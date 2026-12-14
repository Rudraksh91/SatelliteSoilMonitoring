/* The 3D diagrams on vision.html. Every connection comes from hardware/raspberry_pi/SETUP_GUIDE.html, HARDWARE.md and
 * hardware/esp32/README.md. Change those first, then this. Order of `wires` = order of the step-by-step build. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AgriWiring = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  const RED = 0xff5a5a, BLACK = 0x8a9490, GREEN = 0x3ddc84, ORANGE = 0xff9d2e, SKY = 0x7fd4ff, BLUE = 0x4a78ff, DARKRED = 0xc0304a, WHITE = 0xe8fff4;
  // part: [id, name, x, y, width, height, colour, description, pins{name:[dx,dy]}]
  const part = ([id, name, x, y, w, h, color, info, pins]) => ({ id, name, x, y, w, h, color, info, pins: pins || {} });
  const wire = ([from, to, color, name, text]) => ({ from, to, color, name, text });
  const header = n => [n % 2 ? 0.635 : 0.705, +(0.68 - Math.floor((n - 1) / 2) * 0.07).toFixed(3)];
  const piPins = Object.fromEntries([2, 4, 6, 16, 18, 22, 34, 36, 37, 39, 40].map(n => ['p' + n, header(n)]));
  const make = (title, note, parts, wires) => ({ title, note, parts: parts.map(part), wires: wires.map(wire) });

  const pi = make('Pi wiring', 'Layout A: valves wired to the Raspberry Pi. Design from the setup guide, not yet tested on real hardware. Power OFF while wiring.', [
    ['pi', 'Raspberry Pi', -2.35, 0.35, 1.55, 2.35, 0x1f7a4d, 'The brain. Raspberry Pi 3, 4 or Zero 2 W running brain.py. Pin 1 is at the SD card end; even pins are on the board edge.', piPins],
    ['relay', 'Relay board', 0, 0.75, 1.1, 1.65, 0x2456a8, 'Three channels. Use an ACTIVE-HIGH, opto-isolated board, so valves stay shut while the Pi starts. Join the three COM terminals.',
      { vcc: [-0.48, 0.6], gnd: [-0.48, 0.42], in1: [-0.48, 0.18], in2: [-0.48, -0.02], in3: [-0.48, -0.22], com: [0.45, -0.66], no1: [0.45, 0.48], no2: [0.45, 0.0], no3: [0.45, -0.5] }],
    ['v1', 'Valve 1', 2.3, 1.55, 0.7, 0.45, 0x8a5a1e, 'Solenoid valve, zone 1. DC valves need a flyback diode across the coil (stripe to +).', { plus: [-0.35, 0], minus: [0.35, 0] }],
    ['v2', 'Valve 2', 2.3, 0.7, 0.7, 0.45, 0x8a5a1e, 'Solenoid valve, zone 2. DC valves need a flyback diode across the coil.', { plus: [-0.35, 0], minus: [0.35, 0] }],
    ['v3', 'Valve 3', 2.3, -0.15, 0.7, 0.45, 0x8a5a1e, 'Solenoid valve, zone 3. DC valves need a flyback diode across the coil.', { plus: [-0.35, 0], minus: [0.35, 0] }],
    ['supply', 'Valve supply', 1.9, -1.75, 1.0, 0.55, 0x7a3030, '12/24 V DC or 24 V AC, matching your valves. Keep it OFF while wiring.', { plus: [-0.5, 0], minus: [0.5, 0] }],
    ['fuse', 'Fuse', 0.55, -1.75, 0.5, 0.3, 0x9a8a2a, 'Rated a little above the total valve current.', { a: [0.25, 0], b: [-0.25, 0] }],
    ['estop', 'E-stop', -0.25, -1.0, 0.55, 0.5, 0xb02030, 'Emergency-stop button with two normally-closed contacts: A cuts the valve power, B tells the Pi.',
      { a1: [0.27, -0.1], a2: [0.27, 0.15], b1: [-0.27, 0.1], b2: [-0.27, -0.1] }],
    ['divider', '10k + 20k', -1.05, -1.55, 0.5, 0.35, 0x666f6b, 'Two resistors that lower the 5 V flow pulses to 3.3 V: 10k in the signal wire, 20k from GPIO16 to GND.', { in: [0, -0.18], out: [0, 0.18], gnd: [-0.25, 0] }],
    ['flow', 'Flow sensor', -0.35, -2.25, 0.8, 0.4, 0x1c7f9a, 'Optional YF-S201. Fitted in the pipe after the valves. Protects the pump and detects leaks.', { vcc: [-0.4, 0.1], gnd: [-0.4, -0.1], sig: [-0.15, 0.2] }],
    ['led', 'Status LED', -2.3, -1.9, 0.45, 0.35, 0x2f9a40, 'Optional. Lights while any valve is open. Use a 330 ohm resistor.', { a: [0.1, 0.18], k: [-0.1, 0.18] }],
  ], [
    ['pi.p2', 'relay.vcc', RED, 'Relay power', 'Pi 5 V (pin 2) to relay VCC.'],
    ['pi.p6', 'relay.gnd', BLACK, 'Relay ground', 'Pi GND (pin 6) to relay GND.'],
    ['pi.p16', 'relay.in1', GREEN, 'Zone 1 signal', 'GPIO23 (pin 16) to relay IN1.'],
    ['pi.p18', 'relay.in2', GREEN, 'Zone 2 signal', 'GPIO24 (pin 18) to relay IN2.'],
    ['pi.p22', 'relay.in3', GREEN, 'Zone 3 signal', 'GPIO25 (pin 22) to relay IN3.'],
    ['supply.plus', 'fuse.a', ORANGE, 'Supply to fuse', 'Valve supply + to the fuse.'],
    ['fuse.b', 'estop.a1', ORANGE, 'Fuse to E-stop', 'Fuse to E-stop contact A.'],
    ['estop.a2', 'relay.com', ORANGE, 'E-stop to relay', 'E-stop contact A to the three joined COM terminals.'],
    ['relay.no1', 'v1.plus', ORANGE, 'Valve 1 live', 'Relay NO1 to valve 1.'],
    ['relay.no2', 'v2.plus', ORANGE, 'Valve 2 live', 'Relay NO2 to valve 2.'],
    ['relay.no3', 'v3.plus', ORANGE, 'Valve 3 live', 'Relay NO3 to valve 3.'],
    ['v1.minus', 'supply.minus', BLUE, 'Valve 1 return', 'Valve 1 back to supply minus.'],
    ['v2.minus', 'supply.minus', BLUE, 'Valve 2 return', 'Valve 2 back to supply minus.'],
    ['v3.minus', 'supply.minus', BLUE, 'Valve 3 return', 'Valve 3 back to supply minus.'],
    ['pi.p40', 'estop.b1', DARKRED, 'E-stop input', 'GPIO21 (pin 40) to E-stop contact B. Optional.'],
    ['pi.p39', 'estop.b2', DARKRED, 'E-stop input ground', 'GND (pin 39) to the other side of contact B. A press or a cut wire closes every valve.'],
    ['pi.p4', 'flow.vcc', RED, 'Flow sensor power', '5 V (pin 4) to the sensor red wire. Optional.'],
    ['pi.p34', 'flow.gnd', BLACK, 'Flow sensor ground', 'GND (pin 34) to the sensor black wire.'],
    ['flow.sig', 'divider.in', SKY, 'Flow signal', 'Sensor signal wire into the 10k resistor.'],
    ['divider.out', 'pi.p36', SKY, 'Divided signal', '10k resistor to GPIO16 (pin 36).'],
    ['divider.gnd', 'pi.p34', BLACK, 'Divider ground', '20k resistor from GPIO16 to GND.'],
    ['pi.p37', 'led.a', GREEN, 'Status LED', 'GPIO26 (pin 37) to the LED through 330 ohm. Optional.'],
    ['led.k', 'pi.p39', BLACK, 'LED ground', 'LED back to GND.'],
  ]);

  const node = make('Field node', 'Layout B: one ESP32 LoRa node per valve, powered in the field. Never tested on real boards. Fit the antenna before power.', [
    ['solar', 'Solar panel', -2.8, 1.5, 1.0, 0.6, 0x1c3f7a, 'Charges the field battery.', { out: [0, -0.3] }],
    ['ctrl', 'Charge control', -2.8, 0.2, 1.0, 0.6, 0x555f8a, 'Charge controller for panel, battery and load.', { pv: [0, 0.3], bat: [0, -0.3], load: [0.5, -0.1] }],
    ['bat', '12 V battery', -2.8, -1.4, 1.0, 0.7, 0x7a3030, 'Powers the node and the valve. All minus wires join here.', { plus: [-0.2, 0.35], minus: [0.5, -0.2] }],
    ['fuse', 'Fuse', -1.55, -0.55, 0.5, 0.3, 0x9a8a2a, 'In the load output, before everything else.', { a: [-0.25, 0], b: [0, 0.15], c: [0.25, 0] }],
    ['buck', 'Buck 5 V', -1.35, 0.55, 0.7, 0.55, 0x4a6a5a, 'Lowers 12 V to 5 V. Set it to 5.0 V before connecting the ESP32.', { in: [0, -0.28], plus: [0.35, 0.15], minus: [0.35, -0.15] }],
    ['esp', 'ESP32 LoRa', 0.15, 0.55, 1.0, 1.9, 0x1f7a4d, 'Switches ONE valve. Closes it by itself after 3 minutes without a valid radio message.',
      { v5: [-0.5, 0.6], gnd: [-0.5, 0.3], g32: [0.5, 0.45], g33: [0.5, -0.45], g13: [0.5, -0.7], ant: [0, 0.95] }],
    ['ant', 'Antenna', 0.15, 2.15, 0.2, 0.5, 0xb8c8c0, 'LoRa antenna (866 MHz in India). Never transmit without it. Mount high.', { base: [0, -0.25] }],
    ['relay', 'Relay', 1.7, 0.75, 0.7, 1.0, 0x2456a8, 'One active-high relay module. A 10k resistor from GPIO32 to GND keeps it off while the ESP32 boots.',
      { vcc: [-0.35, 0.35], gnd: [-0.35, 0.1], in: [-0.35, -0.2], com: [0, -0.5], no: [0.35, 0] }],
    ['valve', 'Valve', 2.95, 0.75, 0.7, 0.5, 0x8a5a1e, '12 V solenoid valve with a flyback diode.', { plus: [-0.35, 0], minus: [0, -0.25] }],
    ['flow', 'Flow sensor', 1.75, -0.6, 0.8, 0.4, 0x1c7f9a, 'Optional. Use a 10k/20k divider on the signal if the sensor is 5 V.', { sig: [-0.4, 0.05], vcc: [-0.2, 0.2], gnd: [-0.2, -0.2] }],
    ['estop', 'E-stop', 0.15, -1.6, 0.6, 0.5, 0xb02030, 'Two normally-closed contacts: A cuts the valve power, B tells the node.', { a1: [-0.3, -0.05], a2: [0.3, -0.05], b1: [0, 0.25], b2: [-0.3, 0.12] }],
  ], [
    ['solar.out', 'ctrl.pv', ORANGE, 'Panel', 'Solar panel to the charge controller.'],
    ['ctrl.bat', 'bat.plus', ORANGE, 'Battery', 'Charge controller to the 12 V battery.'],
    ['ctrl.load', 'fuse.a', ORANGE, 'Load output', 'Controller load output to the fuse.'],
    ['fuse.b', 'buck.in', ORANGE, '12 V to buck', 'Fused 12 V into the buck converter.'],
    ['buck.plus', 'esp.v5', RED, 'ESP32 power', 'Buck 5 V to the ESP32 5V / VIN pin.'],
    ['buck.minus', 'esp.gnd', BLACK, 'ESP32 ground', 'Buck minus to ESP32 GND.'],
    ['buck.plus', 'relay.vcc', RED, 'Relay power', 'Buck 5 V to the relay module.'],
    ['buck.minus', 'relay.gnd', BLACK, 'Relay ground', 'Buck minus to relay GND.'],
    ['esp.g32', 'relay.in', GREEN, 'Valve signal', 'GPIO32 to relay IN, plus 10k from GPIO32 to GND.'],
    ['fuse.c', 'estop.a1', ORANGE, 'Valve power to E-stop', 'Fused 12 V to E-stop contact A.'],
    ['estop.a2', 'relay.com', ORANGE, 'E-stop to relay', 'E-stop contact A to relay COM.'],
    ['relay.no', 'valve.plus', ORANGE, 'Valve live', 'Relay NO to the valve.'],
    ['valve.minus', 'bat.minus', BLUE, 'Valve return', 'Valve back to battery minus.'],
    ['esp.g13', 'estop.b1', DARKRED, 'E-stop input', 'GPIO13 to E-stop contact B. Optional.'],
    ['estop.b2', 'esp.gnd', BLACK, 'E-stop ground', 'Contact B back to GND.'],
    ['flow.sig', 'esp.g33', SKY, 'Flow signal', 'Sensor signal to GPIO33 (through the divider). Optional.'],
    ['buck.plus', 'flow.vcc', RED, 'Flow sensor power', 'Sensor + to 5 V.'],
    ['buck.minus', 'flow.gnd', BLACK, 'Flow sensor ground', 'Sensor minus to GND.'],
    ['esp.ant', 'ant.base', WHITE, 'Antenna', 'Antenna onto its connector.'],
  ]);

  const system = make('System', 'How one day works, from satellite to valve. This is the design; the field hardware is not tested yet.', [
    ['sat', 'Sentinel-2', -3.0, 1.9, 0.6, 0.35, 0xb8c8c0, 'Free European satellite pictures of the farm, 10 m pixels.', { down: [0, -0.18] }],
    ['wx', 'Weather data', -1.4, 1.9, 0.9, 0.35, 0x555f8a, 'Weather forecast from the internet: rain, temperature, evaporation.', { down: [0, -0.18] }],
    ['cloud', 'Daily job', -2.2, 0.6, 1.5, 0.6, 0x1c3f7a, 'Runs on GitHub every morning: NDVI, water balance and the irrigation decision.', { a: [-0.5, 0.3], b: [0.5, 0.3], out: [0, -0.3] }],
    ['pi', 'Raspberry Pi', -2.2, -0.9, 1.1, 0.7, 0x1f7a4d, 'At home. Reads the decision and applies the safety limits.', { in: [0, 0.35], usb: [0.55, 0] }],
    ['modem', 'LoRa modem', -0.4, -0.9, 0.9, 0.55, 0x2f8a6a, 'ESP32 on the Pi USB port. Only passes messages between cable and radio.', { usb: [-0.45, 0], radio: [0.45, 0] }],
    ['n1', 'Node 1', 1.6, 0.4, 0.8, 0.5, 0x2456a8, 'Field 1. Accepts only signed messages.', { radio: [-0.4, 0], out: [0.4, 0] }],
    ['n2', 'Node 2', 1.6, -0.9, 0.8, 0.5, 0x2456a8, 'Field 2.', { radio: [-0.4, 0], out: [0.4, 0] }],
    ['n3', 'Node 3', 1.6, -2.2, 0.8, 0.5, 0x2456a8, 'Field 3.', { radio: [-0.4, 0], out: [0.4, 0] }],
    ['v1', 'Valve 1', 3.0, 0.4, 0.6, 0.45, 0x8a5a1e, 'Only one valve is open at a time.', { in: [-0.3, 0] }],
    ['v2', 'Valve 2', 3.0, -0.9, 0.6, 0.45, 0x8a5a1e, 'Only one valve is open at a time.', { in: [-0.3, 0] }],
    ['v3', 'Valve 3', 3.0, -2.2, 0.6, 0.45, 0x8a5a1e, 'Only one valve is open at a time.', { in: [-0.3, 0] }],
  ], [
    ['sat.down', 'cloud.a', SKY, 'Satellite picture', 'The satellite picture reaches the daily job.'],
    ['wx.down', 'cloud.b', SKY, 'Weather', 'Weather reaches the daily job.'],
    ['cloud.out', 'pi.in', GREEN, 'Decision', 'The Pi downloads the decision over the internet.'],
    ['pi.usb', 'modem.usb', WHITE, 'USB cable', 'The Pi sends signed commands to the modem.'],
    ['modem.radio', 'n1.radio', ORANGE, 'Radio to node 1', 'LoRa radio, several km in line of sight.'],
    ['modem.radio', 'n2.radio', ORANGE, 'Radio to node 2', 'LoRa radio, several km in line of sight.'],
    ['modem.radio', 'n3.radio', ORANGE, 'Radio to node 3', 'LoRa radio, several km in line of sight.'],
    ['n1.out', 'v1.in', GREEN, 'Open valve 1', 'The node switches its relay.'],
    ['n2.out', 'v2.in', GREEN, 'Open valve 2', 'The node switches its relay.'],
    ['n3.out', 'v3.in', GREEN, 'Open valve 3', 'The node switches its relay.'],
  ]);

  // Sentinel-2 taken apart. A teaching layout: what each unit does is real, the shapes and cable routes are simplified.
  // [id, name, system, where it sits when assembled (null = tucked inside), description]. Listed in the order they are laid out.
  const satParts = [
    ['msi', 'Camera (MSI)', 'camera', [0.25, -1.3, 0.2], 'MultiSpectral Instrument: the telescope that sees a strip 290 km wide in 13 colours.'],
    ['csm', 'Shutter (cal.)', 'camera', null, 'Calibration and shutter mechanism. It closes the camera to protect it, and lets in sunlight through a diffuser to check the sensors stay accurate.'],
    ['mirrors', '3 mirrors', 'camera', null, 'Three curved mirrors gather the light from the fields and focus it.'],
    ['split', 'Light splitter', 'camera', null, 'A special filter that sends visible and near-infrared light one way and short-wave infrared the other.'],
    ['vnir', 'VNIR detectors', 'camera', null, 'Visible and near-infrared sensors. Red (B4) and near-infrared (B8) at 10 m give NDVI; red edge (B5, B8A) at 20 m gives NDRE.'],
    ['swir', 'SWIR detectors', 'camera', null, 'Short-wave infrared sensors (B11, 20 m). Water in leaves absorbs this light, which gives NDMI.'],
    ['rad', 'Cooling plate', 'camera', null, 'A radiator that sheds heat into space, so the infrared sensors stay very cold (about -78 °C).'],
    ['vcu', 'Compressor', 'data', null, 'Video and compression unit. Turns the detector signals into numbers and shrinks them.'],
    ['mem', 'Data memory', 'data', null, 'Stores the pictures until they can be sent down.'],
    ['xband', 'X-band antenna', 'data', [0.95, -1.2, 0.2], 'Sends the pictures down to a ground station at about 520 megabits per second.'],
    ['laser', 'Laser link', 'data', null, 'Optical terminal. Can send pictures by laser to a relay satellite when no ground station is in view.'],
    ['sband', 'S-band antenna', 'data', null, 'The command radio. Ground control sends instructions up and receives health reports.'],
    ['shell', 'Gold foil body', 'body', [0, 0, 0], 'Multi-layer insulation. It keeps the electronics from freezing in shadow and overheating in sunlight.'],
    ['obc', 'Computer', 'control', null, 'The on-board computer. It points the satellite, runs the camera and obeys commands from the ground.'],
    ['strack', 'Star trackers', 'control', [0, 1.15, 0], 'Small cameras that look at the stars to know exactly which way the satellite points.'],
    ['gps', 'GPS antenna', 'control', [0.75, 1.15, 0], 'GNSS receiver: knows where the satellite is, so every picture lands on the right spot of the map.'],
    ['rmu', 'Gyroscopes', 'control', null, 'Rate measurement unit. Feels how fast the satellite is turning.'],
    ['fss', 'Sun sensors', 'control', null, 'Find the Sun, used to keep the solar wing lit and to recover safely after a fault.'],
    ['mag', 'Magnetometer', 'control', null, "Measures the Earth's magnetic field."],
    ['mtq', 'Magnet rods', 'control', null, "Magnetorquers. Electromagnets that push against the Earth's magnetic field to slow down the reaction wheels."],
    ['wheels', 'Reaction wheels', 'control', null, 'Spinning wheels that turn the satellite gently, without burning fuel.'],
    ['thr', 'Fuel + jets', 'control', [-0.8, -0.75, 0], 'Hydrazine fuel tank and small thrusters that keep the orbit at about 786 km.'],
    ['swing', 'Solar wing', 'power', [-2.3, 0, 0], 'Three panels of solar cells turn sunlight into electricity, about 1.7 kW.'],
    ['sadm', 'Solar drive', 'power', null, 'A motor that slowly turns the solar wing so it keeps facing the Sun.'],
    ['pcdu', 'Power unit', 'power', null, 'Shares out the electricity and charges the battery.'],
    ['sbat', 'Li-ion battery', 'power', null, "Keeps everything running while the satellite is in the Earth's shadow, part of every orbit."],
  ];
  const POWER = ORANGE, CONTROL = GREEN, DATA = SKY, LIGHT = 0xffe066, HEAT = RED;
  const satellite = make('Satellite', 'Sentinel-2, the satellite that photographs your farm. Zoom in to take it apart. A teaching model: the shapes and cables are simplified.',
    satParts.map(([id, name, , , info]) => [id, name, 0, 0, 1, 1, 0, info, id === 'shell' ? {} : { c: [0, 0] }]), [
    ['swing.c', 'sadm.c', POWER, 'Solar power', 'Electricity from the solar wing, through the turning joint.'],
    ['sadm.c', 'pcdu.c', POWER, 'Power in', 'From the solar drive to the power unit.'],
    ['pcdu.c', 'sbat.c', POWER, 'Battery charge', 'Charges the battery in sunlight; the battery feeds back in shadow.'],
    ['pcdu.c', 'obc.c', POWER, 'Computer power', 'Power to the on-board computer.'],
    ['pcdu.c', 'msi.c', POWER, 'Camera power', 'Power to the camera.'],
    ['msi.c', 'csm.c', LIGHT, 'Light from the fields', 'Light enters the camera past the open shutter.'],
    ['csm.c', 'mirrors.c', LIGHT, 'To the mirrors', 'The light falls on the three mirrors.'],
    ['mirrors.c', 'split.c', LIGHT, 'Focused light', 'The mirrors focus the light onto the splitter.'],
    ['split.c', 'vnir.c', LIGHT, 'Visible and near-infrared', 'This part of the light goes to the VNIR detectors.'],
    ['split.c', 'swir.c', LIGHT, 'Short-wave infrared', 'The rest of the light goes to the SWIR detectors.'],
    ['swir.c', 'rad.c', HEAT, 'Cooling', 'Heat leaves the infrared sensors through the radiator.'],
    ['vnir.c', 'vcu.c', DATA, 'VNIR signals', 'Detector signals become digital pictures.'],
    ['swir.c', 'vcu.c', DATA, 'SWIR signals', 'Detector signals become digital pictures.'],
    ['vcu.c', 'mem.c', DATA, 'Compressed pictures', 'The smaller files are stored.'],
    ['mem.c', 'xband.c', DATA, 'Downlink', 'Through the antenna to a ground station. Then the pictures are free for anyone to use.'],
    ['mem.c', 'laser.c', DATA, 'Laser downlink', 'Through a relay satellite when that is quicker.'],
    ['sband.c', 'obc.c', CONTROL, 'Commands and health', 'Instructions from the ground, and health reports back.'],
    ['obc.c', 'csm.c', CONTROL, 'Shutter control', 'The computer opens and closes the shutter.'],
    ['strack.c', 'obc.c', CONTROL, 'Which way am I facing', 'The star trackers tell the computer the exact direction.'],
    ['gps.c', 'obc.c', CONTROL, 'Where am I', 'GPS position and time for every picture.'],
    ['rmu.c', 'obc.c', CONTROL, 'Turning speed', 'The gyroscopes report every small turn.'],
    ['fss.c', 'obc.c', CONTROL, 'Where is the Sun', 'Sun direction for power and safety.'],
    ['mag.c', 'obc.c', CONTROL, 'Magnetic field', 'Field reading used to drive the magnet rods.'],
    ['obc.c', 'mtq.c', CONTROL, 'Magnetic steering', 'The computer switches the magnet rods.'],
    ['obc.c', 'wheels.c', CONTROL, 'Turning', 'The computer speeds wheels up or down to keep the camera aimed at the ground.'],
    ['obc.c', 'thr.c', CONTROL, 'Orbit correction', 'Short thruster firings when ground control asks for them.'],
  ]);
  satellite.poses = Object.fromEntries(satParts.map(([id, , system, at]) => [id, { system, at }]));
  satellite.hint = 'Zoom in (two pinches apart) to take it apart. Point at a part to learn what it does.';

  return { system, pi, node, satellite };
});
