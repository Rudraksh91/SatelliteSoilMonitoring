/* Turns MediaPipe hand landmarks (21 points per hand) into simple actions. No DOM here, so node can test it. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AgriGestures = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  const d = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  /** lm: 21 {x,y} in 0..1; aspect = video width / height. Returns {pose, x, y} in mirrored (selfie) coordinates. */
  function readHand(lm, aspect, wasPinch) {
    const p = lm.map(q => ({ x: (1 - q.x) * aspect, y: q.y }));
    const size = d(p[0], p[9]) || 1e-6;
    const extended = [[8, 6], [12, 10], [16, 14], [20, 18]].filter(([t, j]) => d(p[0], p[t]) > d(p[0], p[j]) * 1.1).length;
    const gap = d(p[4], p[8]) / size;
    const indexOut = d(p[0], p[8]) > d(p[0], p[5]) * 1.15;   // separates a pinch from a closed fist
    let pose = 'other', at = p[9];
    if (indexOut && gap < (wasPinch ? 0.5 : 0.32)) { pose = 'pinch'; at = { x: (p[4].x + p[8].x) / 2, y: (p[4].y + p[8].y) / 2 }; }
    else if (extended === 0 && !indexOut) pose = 'fist';
    else if (extended === 4) pose = 'open';
    else if (extended === 2 && d(p[0], p[8]) > d(p[0], p[6]) * 1.1 && d(p[0], p[12]) > d(p[0], p[10]) * 1.1) pose = 'two';
    else if (extended === 1 && indexOut && d(p[0], p[8]) > d(p[0], p[6]) * 1.1) { pose = 'point'; at = p[8]; }
    return { pose, x: at.x / aspect, y: at.y };
  }

  /** Stateful: feed every frame's hands and a time in ms, get back actions:
   *  {type:'rotate',dx,dy} {type:'zoom',factor} {type:'next'} {type:'prev'} {type:'reset'} {type:'point',x,y} {type:'step',by} */
  function createController() {
    let drag = null, span = null, trail = [], fistAt = null, fistDone = false, quietUntil = 0;
    return function update(hands, t) {
      const out = [], pinches = hands.filter(h => h.pose === 'pinch');
      if (pinches.length === 2) {
        const s = d(pinches[0], pinches[1]);
        if (span && s > 0.02) out.push({ type: 'zoom', factor: s / span });
        span = s; drag = null;
      } else {
        span = null;
        if (pinches.length === 1) {
          const h = pinches[0];
          if (drag && d(drag, h) < 0.25) out.push({ type: 'rotate', dx: h.x - drag.x, dy: h.y - drag.y });
          drag = { x: h.x, y: h.y };
        } else drag = null;
      }
      const one = hands.length === 1 ? hands[0] : null;
      if (one && one.pose === 'point') out.push({ type: 'point', x: one.x, y: one.y });
      if (one && one.pose === 'open' && t >= quietUntil) {
        trail.push({ x: one.x, y: one.y, t });
        while (t - trail[0].t > 350) trail.shift();
        const dx = one.x - trail[0].x, dy = one.y - trail[0].y;
        let action = null;
        if (Math.abs(dx) > 0.22 && Math.abs(dx) > 2 * Math.abs(dy)) action = { type: dx < 0 ? 'next' : 'prev' };
        else if (Math.abs(dy) > 0.22 && Math.abs(dy) > 2 * Math.abs(dx)) action = { type: 'step', by: dy < 0 ? 1 : -1 };
        if (action) { out.push(action); trail = []; quietUntil = t + 900; }
      } else trail = [];
      if (one && one.pose === 'fist') {
        if (fistAt === null) fistAt = t;
        if (!fistDone && t - fistAt > 800) { out.push({ type: 'reset' }); fistDone = true; }
      } else { fistAt = null; fistDone = false; }
      return out;
    };
  }
  return { readHand, createController };
});
