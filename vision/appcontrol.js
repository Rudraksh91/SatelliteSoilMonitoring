/* Hand control for the whole web app (dashboard and farmer app): a pointer you steer with your hand.
 * The camera is read in the browser; no video is stored or sent. Needs vision/gestures.js loaded first. */
(function (root) {
  'use strict';

  // ───────── hand poses -> pointer actions (no page code here, so node can test it) ─────────
  function createPointer() {
    let cursor = null, held = false, from = null, dragging = false, frames = 0, last = '', scrollY = null, span = null, trail = [], quiet = 0;
    const d = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
    const clamp = v => Math.min(Math.max(v, 0), 1);
    const toScreen = p => ({ x: clamp((p.x - 0.2) / 0.6), y: clamp((p.y - 0.25) / 0.5) });   // the middle of the picture reaches the whole screen
    const release = type => { from = null; dragging = false; if (!held) return []; held = false; return [{ type }]; };

    /** hands: [{pose, x, y, knuckle:{x,y}}], t in ms */
    return function update(hands, t) {
      const out = [], one = hands.length === 1 ? hands[0] : null, pose = one ? one.pose : '';
      frames = pose === last ? frames + 1 : 1; last = pose;
      if (!one) out.push(...release('cancel'));             // a hand that disappears must never finish a click

      if (hands.length === 2 && hands.every(h => h.pose === 'pinch')) {
        const s = d(hands[0], hands[1]);
        if (span && s / span > 1.25) { out.push({ type: 'zoom', in: true }); span = s; }
        else if (span && s / span < 0.8) { out.push({ type: 'zoom', in: false }); span = s; }
        else if (!span) span = s;
      } else span = null;

      if (pose === 'point' || pose === 'pinch') {
        const target = toScreen(one.knuckle);               // the knuckle hardly moves when you pinch, so clicks land where you aimed
        const k = cursor ? Math.min(Math.max(d(cursor, target) * 6, 0.15), 0.85) : 1;
        const next = cursor ? { x: cursor.x + (target.x - cursor.x) * k, y: cursor.y + (target.y - cursor.y) * k } : target;
        if (pose === 'point') { out.push(...release('up')); cursor = next; out.push({ type: 'move', x: next.x, y: next.y }); }
        else {
          if (!from) from = target;
          if (!held && frames >= 2) { held = true; if (!cursor) cursor = target; out.push({ type: 'down' }); }
          if (held && d(target, from) > 0.04) dragging = true;
          if (dragging) { const dx = next.x - cursor.x, dy = next.y - cursor.y; cursor = next; out.push({ type: 'drag', x: next.x, y: next.y, dx, dy }); }
        }
      } else if (one) out.push(...release('up'));

      if (pose === 'two') { if (scrollY !== null && frames >= 3 && Math.abs(one.y - scrollY) > 0.004) out.push({ type: 'scroll', dy: one.y - scrollY }); scrollY = one.y; }
      else scrollY = null;

      if (pose === 'open' && t >= quiet) {
        trail.push({ x: one.x, y: one.y, t }); trail = trail.filter(p => t - p.t <= 350);
        const dx = one.x - trail[0].x, dy = one.y - trail[0].y;
        if (Math.abs(dx) > 0.22 && Math.abs(dx) > 2 * Math.abs(dy)) { out.push({ type: 'swipe', next: dx < 0 }); trail = []; quiet = t + 1000; }
      } else trail = [];
      return out;
    };
  }

  /** Controls that act on the pump, valves or saved data need a long pinch. Stopping and closing never do. */
  function isRisky(label, ids) {
    const s = (ids + ' ' + label).toLowerCase();
    if (/stop|pc-off|force off|close|cancel|\bback\b|\bnav\(|openpumpmodal/.test(s)) return false;
    return /pump|valve|irr|water|send|deploy|sign|delete|btndel|remove|revoke|pair|force|manual|mode-btn|setirrigmode|btnfull|btnrain|consent|key|pc-|ap-/.test(s);
  }

  if (typeof module === 'object' && module.exports) { module.exports = { createPointer, isRisky }; return; }
  if (window.top !== window) return;                        // inside the dashboard's frame: the dashboard's pointer already works here

  // ───────── page side ─────────
  const HOLD_MS = 1500, KEY = 'agrisat-hands';
  const store = v => { try { if (v === undefined) return sessionStorage.getItem(KEY); sessionStorage.setItem(KEY, v); } catch (e) { return null; } };
  const style = document.createElement('style');
  style.textContent = `
    #hc-btn{position:fixed;left:96px;bottom:44px;z-index:100000;font:600 12px ui-monospace,Menlo,monospace;color:#d8f5e8;background:rgba(4,20,17,.92);border:1px solid #4cc38a;border-radius:20px;padding:8px 14px;cursor:pointer}
    #hc-box{position:fixed;left:96px;bottom:88px;z-index:100000;width:230px;background:rgba(4,20,17,.94);border:1px solid rgba(76,195,138,.4);border-radius:8px;padding:8px;color:#d8f5e8;font:11px/1.5 ui-monospace,Menlo,monospace;display:none;pointer-events:none}
    #hc-box .v{position:relative;transform:scaleX(-1)} #hc-box video,#hc-box canvas{width:100%;display:block;border-radius:4px} #hc-box canvas{position:absolute;inset:0;height:100%}
    #hc-state{margin:5px 0;color:#ffd58a;font-weight:700}
    #hc-cur{position:fixed;left:0;top:0;z-index:100001;width:26px;height:26px;margin:-13px 0 0 -13px;border-radius:50%;border:2px solid #ffd54a;box-shadow:0 0 12px rgba(255,213,74,.7);pointer-events:none;display:none}
    #hc-cur.down{background:rgba(255,213,74,.45)}
    #hc-cur i{position:absolute;inset:-9px;border-radius:50%;background:conic-gradient(#ff8a3d var(--p,0%),transparent 0);-webkit-mask:radial-gradient(transparent 58%,#000 60%);mask:radial-gradient(transparent 58%,#000 60%)}
    @media (max-width:760px),(pointer:coarse){#hc-btn,#hc-box{display:none!important}}`;
  document.head.appendChild(style);
  const make = html => { const t = document.createElement('template'); t.innerHTML = html.trim(); return document.body.appendChild(t.content.firstChild); };
  const btn = make('<button type="button" id="hc-btn">✋ Hand control</button>');
  const box = make(`<div id="hc-box"><div class="v"><video playsinline muted></video><canvas></canvas></div><div id="hc-state">Starting…</div>
    ☝️ point = move · 🤏 pinch = click<br>pinch + move = drag · ✌️ scroll<br>✋ swipe = next page<br>🤏🤏 apart / together = map zoom<br>Pump controls: hold the pinch 1.5 s<br>Press Esc to switch off</div>`);
  const cur = make('<div id="hc-cur"><i></i></div>');
  const video = box.querySelector('video'), skel = box.querySelector('canvas'), ctx = skel.getContext('2d'), state = box.querySelector('#hc-state');

  let pos = { x: innerWidth / 2, y: innerHeight / 2 }, press = null;

  /** What is under the pointer, looking into the farmer app's frame too. */
  function under() {
    let el = document.elementFromPoint(pos.x, pos.y), x = pos.x, y = pos.y;
    if (el && el.tagName === 'IFRAME' && el.contentDocument) { const r = el.getBoundingClientRect(); x -= r.left; y -= r.top; el = el.contentDocument.elementFromPoint(x, y) || el; }
    return el && { el, x, y, win: el.ownerDocument.defaultView };
  }
  function fire(el, type, win, x, y, extra) {
    const Kind = type === 'wheel' ? win.WheelEvent : type.startsWith('pointer') && win.PointerEvent ? win.PointerEvent : win.MouseEvent;
    el.dispatchEvent(new Kind(type, Object.assign({ bubbles: true, cancelable: true, composed: true, view: win, clientX: x, clientY: y, button: 0, pointerId: 1, isPrimary: true }, extra)));
  }
  const CLICKABLE = 'button,a,input,select,textarea,label,summary,[onclick],[role=button],tr[data-id],.leaflet-container';
  function risky(el) {
    const c = el.closest(CLICKABLE) || el;
    if (c.classList.contains('leaflet-container')) return false;
    const ids = [c.id, c.getAttribute('onclick'), c.closest('#pump-modal,#manual-content') ? 'pump-' : ''].join(' ');
    return isRisky((c.textContent || '').slice(0, 80) + ' ' + (c.title || ''), ids);
  }
  function click(p) {
    const { el, win, x, y } = p, field = el.closest('select,input,textarea');
    if (field && field.tagName === 'SELECT') {                // a list cannot be opened from code, so each pinch picks the next entry
      field.selectedIndex = (field.selectedIndex + 1) % field.options.length;
      field.dispatchEvent(new win.Event('input', { bubbles: true })); field.dispatchEvent(new win.Event('change', { bubbles: true }));
    } else { if (field) field.focus(); fire(el, 'click', win, x, y); }
  }
  function scroller(el) {
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      if (n.scrollHeight > n.clientHeight + 2 && /auto|scroll/.test(n.ownerDocument.defaultView.getComputedStyle(n).overflowY)) return n;
    }
    return el.ownerDocument.scrollingElement;
  }
  function slide(p) {                                          // drag a slider to the pointer
    const r = p.el.getBoundingClientRect(), u = under(); if (!u) return;
    const min = +p.el.min || 0, max = +(p.el.max || 100);
    p.el.value = min + Math.min(Math.max((u.x - r.left) / r.width, 0), 1) * (max - min);
    p.el.dispatchEvent(new p.win.Event('input', { bubbles: true })); p.el.dispatchEvent(new p.win.Event('change', { bubbles: true }));
  }
  function endPress() { press = null; cur.classList.remove('down'); cur.style.setProperty('--p', '0%'); }

  function perform(a) {
    if (a.type === 'move' || a.type === 'drag') {
      pos = { x: a.x * (innerWidth - 1), y: a.y * (innerHeight - 1) };
      cur.style.display = 'block'; cur.style.transform = `translate(${pos.x}px,${pos.y}px)`;
      const u = under(); if (!u) return;
      if (a.type === 'move') { fire(u.el, 'mousemove', u.win, u.x, u.y); return; }
      if (!press) return;
      if (press.el.type === 'range') return slide(press);
      press.dragged = true;
      if (press.map) { fire(u.el, 'mousemove', u.win, u.x, u.y, { buttons: 1 }); fire(u.el, 'pointermove', u.win, u.x, u.y, { buttons: 1 }); }
      else scroller(press.el).scrollBy({ top: -a.dy * innerHeight, behavior: 'instant' });   // the page follows your hand, like a touch screen
    } else if (a.type === 'down') {
      const u = under(); if (!u) return;
      press = Object.assign(u, { map: !!u.el.closest('.leaflet-container'), risky: risky(u.el), since: performance.now(), dragged: false, done: false });
      cur.style.display = 'block'; cur.classList.add('down');
      if (!press.risky) { fire(u.el, 'pointerdown', u.win, u.x, u.y, { buttons: 1 }); fire(u.el, 'mousedown', u.win, u.x, u.y, { buttons: 1 }); }
    } else if (a.type === 'up' || a.type === 'cancel') {
      if (!press) return;
      const u = under();
      if (!press.risky) { const t = u || press; fire(t.el, 'pointerup', t.win, t.x, t.y); fire(t.el, 'mouseup', t.win, t.x, t.y); }
      if (a.type === 'up' && !press.risky && !press.dragged) click(press);
      endPress();
    } else if (a.type === 'scroll') {
      const u = under(); if (u) scroller(u.el).scrollBy({ top: -a.dy * innerHeight * 2, behavior: 'instant' });
    } else if (a.type === 'zoom') {
      const u = under(); if (u && u.el.closest('.leaflet-container')) fire(u.el, 'wheel', u.win, u.x, u.y, { deltaY: a.in ? -120 : 120 });
    } else if (a.type === 'swipe') {
      const tabs = [...document.querySelectorAll('aside button.nav-btn[data-page]')].filter(b => b.offsetParent);
      const i = tabs.findIndex(b => b.classList.contains('border-r-2'));
      if (tabs.length) tabs[(i + (a.next ? 1 : -1) + tabs.length) % tabs.length].click();
    }
  }
  function tickHold() {                                        // the orange ring fills, then the protected button is pressed once
    if (!press || !press.risky || press.done) return;
    if (press.dragged) return endPress();
    const done = (performance.now() - press.since) / HOLD_MS;
    cur.style.setProperty('--p', Math.min(done, 1) * 100 + '%');
    if (done >= 1) { press.done = true; click(press); }
  }

  // ───────── camera ─────────
  const BONES = [[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],[13,17],[17,18],[18,19],[19,20],[0,17]];
  let stream = null, tracker = null, lastFrame = -1, wasPinch = [], pointer = null;
  function stop(remember = true) {
    stream?.getTracks().forEach(t => t.stop()); stream = null;
    if (press) perform({ type: 'cancel' });
    box.style.display = 'none'; cur.style.display = 'none'; btn.textContent = '✋ Hand control';
    if (remember) store('0');
  }
  async function start() {
    btn.disabled = true; box.style.display = 'block'; state.textContent = 'Allow the camera…';
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: 'user' }, audio: false });
      video.srcObject = stream; await video.play();
      if (!tracker) {
        state.textContent = 'Loading hand model…';
        const base = 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14';
        const mp = await import(base + '/vision_bundle.mjs');
        tracker = await mp.HandLandmarker.createFromOptions(await mp.FilesetResolver.forVisionTasks(base + '/wasm'), {
          baseOptions: { modelAssetPath: 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task', delegate: 'GPU' },
          runningMode: 'VIDEO', numHands: 2,
        });
      }
      pointer = createPointer(); state.textContent = 'Point one finger to start';
      btn.textContent = '✋ Turn hand control off'; store('1');
      requestAnimationFrame(loop);
    } catch (e) { stop(); alert('Hand control could not start: ' + (e.message || e.name)); }
    btn.disabled = false;
  }
  function loop() {
    if (!stream) return;
    requestAnimationFrame(loop);
    tickHold();
    if (video.readyState < 2 || video.currentTime === lastFrame) return;
    lastFrame = video.currentTime;
    const t = performance.now(), found = tracker.detectForVideo(video, t).landmarks, aspect = video.videoWidth / video.videoHeight;
    const hands = found.map((lm, i) => Object.assign(AgriGestures.readHand(lm, aspect, wasPinch[i]), { knuckle: { x: 1 - lm[5].x, y: lm[5].y } }));
    wasPinch = hands.map(h => h.pose === 'pinch');
    pointer(hands, t).forEach(perform);
    skel.width = video.videoWidth; skel.height = video.videoHeight; ctx.lineWidth = 4; ctx.strokeStyle = '#4cc38a'; ctx.beginPath();
    found.forEach(lm => BONES.forEach(([a, b]) => { ctx.moveTo(lm[a].x * skel.width, lm[a].y * skel.height); ctx.lineTo(lm[b].x * skel.width, lm[b].y * skel.height); }));
    ctx.stroke();
    state.textContent = press?.risky && !press.done ? 'Keep pinching to confirm…' : hands.length ? hands.map(h => h.pose).join(' + ') : 'Show your hand';
  }
  btn.onclick = () => (stream ? stop() : start());
  addEventListener('keydown', e => { if (e.key === 'Escape' && stream) stop(); });
  addEventListener('pagehide', () => stop(false));             // stays "on" for the next page of the app
  if (store() === '1' && matchMedia('(pointer:fine) and (min-width:761px)').matches) start();
  window.AgriHands = { perform, tickHold };                    // lets a test drive the pointer without a camera
})(typeof self !== 'undefined' ? self : this);
