// node tests/test_wiring.js — the 3D diagrams must stay consistent with the project's guides.
const assert = require('assert');
const fs = require('fs');
const W = require('../vision/wiring.js');

for (const d of Object.values(W)) {
  const pins = new Set(d.parts.flatMap(p => Object.keys(p.pins).map(k => p.id + '.' + k)));
  for (const w of d.wires) assert(pins.has(w.from) && pins.has(w.to), d.title + ': unknown pin in ' + w.name);
  for (const p of d.parts.filter(p => Object.keys(p.pins).length)) assert(d.wires.some(w => [w.from, w.to].some(e => e.startsWith(p.id + '.'))), d.title + ': ' + p.id + ' has no wire');
}
const link = (d, a, b) => d.wires.some(w => w.from === a && w.to === b);
const hw = fs.readFileSync(__dirname + '/../hardware/raspberry_pi/HARDWARE.md', 'utf8');
for (const [bcm, pin, to] of [[23, 16, 'relay.in1'], [24, 18, 'relay.in2'], [25, 22, 'relay.in3']]) {
  assert(hw.includes(`GPIO${bcm} (${pin})`)); assert(link(W.pi, 'pi.p' + pin, to));
}
assert(hw.includes('GPIO16 (36)') && link(W.pi, 'divider.out', 'pi.p36'));
assert(hw.includes('GPIO21 (40)') && link(W.pi, 'pi.p40', 'estop.b1'));
const esp = fs.readFileSync(__dirname + '/../hardware/esp32/README.md', 'utf8');
for (const [gpio, a, b] of [[32, 'esp.g32', 'relay.in'], [33, 'flow.sig', 'esp.g33'], [13, 'esp.g13', 'estop.b1']]) {
  assert(esp.includes('GPIO' + gpio)); assert(link(W.node, a, b));
}
console.log('wiring tests OK');
