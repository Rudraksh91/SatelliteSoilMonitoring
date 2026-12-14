// node tests/test_gestures.js
const assert = require('assert');
const G = require('../vision/gestures.js');

// A synthetic upright hand: wrist at the bottom, fingers up. `curl` folds the four fingers, `pinch` brings the thumb to the index tip.
function hand({ curl = false, pinch = false } = {}) {
  const lm = Array.from({ length: 21 }, () => ({ x: 0.5, y: 0.8 }));
  [[5, 0.45], [9, 0.5], [13, 0.55], [17, 0.6]].forEach(([base, x]) => {
    lm[base] = { x, y: 0.62 };
    lm[base + 1] = { x, y: 0.54 };
    lm[base + 2] = { x, y: curl ? 0.62 : 0.48 };
    lm[base + 3] = { x, y: curl ? 0.68 : 0.42 };
  });
  lm[4] = pinch ? { x: 0.45, y: 0.43 } : { x: 0.32, y: 0.62 };
  return lm;
}
const read = o => G.readHand(hand(o), 16 / 9, false);
assert.strictEqual(read({}).pose, 'open');
assert.strictEqual(read({ curl: true }).pose, 'fist');
assert.strictEqual(read({ pinch: true }).pose, 'pinch');

const at = (pose, x, y = 0.5) => ({ pose, x, y });
let c = G.createController();
c([at('pinch', 0.5)], 0);
let a = c([at('pinch', 0.55)], 30);
assert.strictEqual(a[0].type, 'rotate'); assert(Math.abs(a[0].dx - 0.05) < 1e-9);

c = G.createController();
c([at('pinch', 0.4), at('pinch', 0.6)], 0);
a = c([at('pinch', 0.3), at('pinch', 0.7)], 30);
assert.strictEqual(a[0].type, 'zoom'); assert(Math.abs(a[0].factor - 2) < 1e-9);

c = G.createController();
const seen = [];
for (let i = 0; i <= 8; i++) seen.push(...c([at('open', 0.8 - i * 0.05)], i * 30));
assert.deepStrictEqual(seen.map(s => s.type), ['next'], 'one swipe gives exactly one change');

c = G.createController();
const held = [];
for (let t = 0; t <= 2000; t += 100) held.push(...c([at('fist', 0.5)], t));
assert.deepStrictEqual(held.map(s => s.type), ['reset']);
const pointing = hand({ curl: true });
[[6, 0.54], [7, 0.48], [8, 0.42]].forEach(([i, y]) => pointing[i] = { x: 0.45, y });
assert.strictEqual(G.readHand(pointing, 16 / 9, false).pose, 'point');
assert.strictEqual(G.createController()([at('point', 0.3, 0.4)], 0)[0].type, 'point');

c = G.createController();
const up = [];
for (let i = 0; i <= 8; i++) up.push(...c([at('open', 0.5, 0.8 - i * 0.05)], i * 30));
assert.deepStrictEqual(up, [{ type: 'step', by: 1 }], 'swipe up is one step');
console.log('gesture tests OK');
