// node tests/test_appcontrol.js
const assert = require('assert');
const { createPointer, isRisky } = require('../vision/appcontrol.js');

const hand = (pose, x = 0.5, y = 0.5) => ({ pose, x, y, knuckle: { x, y } });
const run = (p, frames) => frames.flatMap((h, i) => p(h, i * 30));
const types = a => a.map(x => x.type);

assert.deepStrictEqual(types(run(createPointer(), [[hand('point')], [hand('pinch')], [hand('pinch')], [hand('point')]])), ['move', 'down', 'up', 'move'], 'one pinch is one click');
assert.deepStrictEqual(types(run(createPointer(), [[hand('pinch')], [hand('pinch')], []])), ['down', 'cancel'], 'a lost hand cancels, it never clicks');
assert(types(run(createPointer(), [[hand('pinch', 0.4)], [hand('pinch', 0.4)], [hand('pinch', 0.55)]])).includes('drag'));
assert(run(createPointer(), [0, 1, 2, 3, 4].map(i => [hand('two', 0.5, 0.4 + i * 0.03)])).every(a => a.type === 'scroll' && a.dy > 0));
assert.deepStrictEqual(run(createPointer(), [0, 1, 2, 3, 4, 5, 6].map(i => [hand('open', 0.8 - i * 0.05)])), [{ type: 'swipe', next: true }]);
assert.deepStrictEqual(run(createPointer(), [[hand('pinch', 0.4), hand('pinch', 0.6)], [hand('pinch', 0.3), hand('pinch', 0.7)]]), [{ type: 'zoom', in: true }]);
assert.deepStrictEqual(run(createPointer(), [[hand('fist')], [hand('other')]]), []);

for (const [label, ids] of [['Force on', 'pc-on'], ['OPEN', "v1-btn toggleValve(1)"], ['Manual mode', "mode-btn-manual setIrrigMode('manual')"], ['I watered', 'btnIrr'],
  ['Send plan to my pump', ''], ['Delete farm', 'btnDel'], ['Deploy', 'opt-deploy-btn deployAutoOpt()']]) assert(isRisky(label, ids), label + ' needs a long pinch');
for (const [label, ids] of [['STOP ALL', 'stopAllValves()'], ['Force off', 'pc-off'], ['Close', 'closePumpModal()'], ['Automation Logic', "nav('auto')"], ['Pump control', 'pump-btn openPumpModal()'],
  ['Refresh', 'btnRefresh'], ['Farmers', "nav('farmers')"]]) assert(!isRisky(label, ids), label + ' is a normal click');
console.log('app hand-control tests OK');
