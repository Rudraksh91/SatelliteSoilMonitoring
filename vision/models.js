// Realistic-looking 3D parts for the wiring views of vision.html. Everything is drawn here in code; no photographs.
// Each part is built flat in the x-y plane, facing +z, inside its w x h footprint, with terminals at the pins given in wiring.js.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

export function partFactory(renderer, extras) {
  const env = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  const cache = {};
  const mat = (color, metalness = 0.1, roughness = 0.55, o) => cache[color + '/' + metalness + '/' + roughness + (o ? JSON.stringify(o) : '')] ||=
    new THREE.MeshStandardMaterial(Object.assign({ color, metalness, roughness, envMap: env, envMapIntensity: 0.45 }, o));
  const M = {
    steel: mat(0xc7ccd1, 0.95, 0.3), gold: mat(0xe0b64a, 1, 0.28), brass: mat(0xc99a45, 1, 0.34), copper: mat(0xb87333, 1, 0.35),
    black: mat(0x15171a, 0.2, 0.45), chip: mat(0x23262b, 0.35, 0.38), white: mat(0xe9e9e4, 0.05, 0.6), grey: mat(0x8d9296, 0.3, 0.5),
    red: mat(0xc4171f, 0.1, 0.3), yellow: mat(0xf0c419, 0.1, 0.45), blue: mat(0x1661c9, 0.1, 0.35), green: mat(0x1d8a46, 0.1, 0.5),
    tan: mat(0xd9b98a, 0.05, 0.6), glass: mat(0xcfe6f2, 0.2, 0.05, { transparent: true, opacity: 0.35 }),
  };

  // ── drawing helpers ──
  function canvas(w, h, draw, scale = 320) {
    const c = document.createElement('canvas'); c.width = Math.ceil(w * scale); c.height = Math.ceil(h * scale);
    draw(c.getContext('2d'), c.width, c.height, scale);
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = renderer.capabilities.getMaxAnisotropy(); return t;
  }
  function kit(g) {
    const add = (geo, m, x, y, z) => { const o = new THREE.Mesh(geo, m); o.position.set(x, y, z); g.add(o); return o; };
    const box = (w, h, d, m, x, y, z) => add(new THREE.BoxGeometry(w, h, d), m, x, y, z);
    const cyl = (r, d, m, x, y, z, seg = 24, r2 = r) => { const o = add(new THREE.CylinderGeometry(r, r2, d, seg), m, x, y, z); o.rotation.x = Math.PI / 2; return o; };   // standing on the board
    const rod = (r, len, m, x, y, z, seg = 20) => { const o = add(new THREE.CylinderGeometry(r, r, len, seg), m, x, y, z); o.rotation.z = Math.PI / 2; return o; };          // lying left-right
    const rounded = (w, h, d, r, m, x, y, z) => {
      const s = new THREE.Shape(), a = -w / 2, b = -h / 2;
      s.moveTo(a + r, b); s.lineTo(-a - r, b); s.quadraticCurveTo(-a, b, -a, b + r); s.lineTo(-a, -b - r); s.quadraticCurveTo(-a, -b, -a - r, -b);
      s.lineTo(a + r, -b); s.quadraticCurveTo(a, -b, a, -b - r); s.lineTo(a, b + r); s.quadraticCurveTo(a, b, a + r, b);
      const bevel = Math.min(0.015, d / 4);
      return add(new THREE.ExtrudeGeometry(s, { depth: d - bevel * 2, bevelThickness: bevel, bevelSize: bevel, bevelSegments: 2 }), m, x, y, z - d / 2 + bevel);
    };
    const print = (w, h, x, y, z, draw, scale) => add(new THREE.PlaneGeometry(w, h),
      new THREE.MeshStandardMaterial({ map: canvas(w, h, draw, scale), transparent: true, roughness: 0.6, metalness: 0.05 }), x, y, z);
    const text = (str, size, x, y, z, color = '#eef7f0') => {
      const w = str.length * size * 0.62 + size * 0.4;
      return print(w, size * 1.3, x, y, z, (c, W, H) => { c.fillStyle = color; c.font = `600 ${H * 0.72}px ui-monospace,Menlo,monospace`; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(str, W / 2, H / 2); }, 600);
    };
    // a circuit board: coloured solder mask with copper tracks, pads and drilled holes; top face at z = 0.04
    const board = (w, h, color, track) => {
      rounded(w, h, 0.05, 0.05, mat(color, 0.15, 0.45), 0, 0, 0.015);
      print(w * 0.96, h * 0.96, 0, 0, 0.0415, (c, W, H) => {
        let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
        c.strokeStyle = track; c.fillStyle = track; c.lineWidth = 2;
        for (let i = 0; i < 90; i++) {
          let x = rnd() * W, y = rnd() * H; c.beginPath(); c.moveTo(x, y);
          for (let k = 0; k < 3; k++) { if (k % 2) y += (rnd() - 0.5) * H * 0.3; else x += (rnd() - 0.5) * W * 0.5; c.lineTo(x, y); }
          c.stroke(); c.beginPath(); c.arc(x, y, 3, 0, 7); c.fill();
        }
      });
      for (const [x, y] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) { cyl(0.045, 0.004, M.gold, x * (w / 2 - 0.08), y * (h / 2 - 0.08), 0.044); cyl(0.024, 0.006, M.black, x * (w / 2 - 0.08), y * (h / 2 - 0.08), 0.046); }
    };
    const pin = (x, y, z = 0.04) => { box(0.045, 0.045, 0.03, M.black, x, y, z + 0.015); box(0.016, 0.016, 0.11, M.gold, x, y, z + 0.07); };
    const screw = (x, y, z, m = M.blue) => { box(0.15, 0.13, 0.1, m, x, y, z); cyl(0.038, 0.02, M.steel, x, y, z + 0.06); box(0.06, 0.012, 0.004, M.black, x, y, z + 0.072).rotation.z = 0.7; };
    const chip = (w, h, x, y, label) => { box(w, h, 0.05, M.chip, x, y, 0.065); for (let i = 0; i < 6; i++) { const t = -w / 2 + (i + 0.5) * w / 6; box(w / 14, 0.04, 0.012, M.steel, x + t, y + h / 2 + 0.012, 0.048); box(w / 14, 0.04, 0.012, M.steel, x + t, y - h / 2 - 0.012, 0.048); } if (label) text(label, Math.min(0.07, w / label.length * 1.4), x, y, 0.093, '#aab2bb'); };
    const cap = (x, y, r = 0.06, hgt = 0.14) => { cyl(r, hgt, M.steel, x, y, 0.04 + hgt / 2); cyl(r * 0.7, 0.004, M.black, x, y, 0.042 + hgt); };
    const led = (x, y, color) => box(0.05, 0.035, 0.025, mat(color, 0, 0.3, { emissive: color, emissiveIntensity: 0.9 }), x, y, 0.055);
    const smd = (x, y, n, dy = 0.06) => { for (let i = 0; i < n; i++) { box(0.05, 0.028, 0.02, M.tan, x, y - i * dy, 0.052); box(0.012, 0.03, 0.022, M.steel, x - 0.028, y - i * dy, 0.052); box(0.012, 0.03, 0.022, M.steel, x + 0.028, y - i * dy, 0.052); } };
    return { add, box, cyl, rod, rounded, print, text, board, pin, screw, chip, cap, led, smd };
  }

  // ── the parts ──
  const models = {
    // Raspberry Pi 3 / 4, upright: SD card at the top, 40-pin header on the right, USB and network at the bottom
    pi(k, p) {
      const { w, h } = p;
      k.board(w, h, 0x0f7a3d, '#2ea862');
      for (let n = 1; n <= 40; n++) { const [x, y] = p.pins['p' + n] || [w / 2 - (n % 2 ? 0.14 : 0.07), 0.68 - Math.floor((n - 1) / 2) * 0.07]; k.pin(x, y); }
      k.box(0.15, 1.42, 0.02, M.black, w / 2 - 0.105, 0.015, 0.05);
      k.text('1', 0.07, w / 2 - 0.23, 0.68, 0.045); k.text('2', 0.07, w / 2 - 0.07, 0.79, 0.045); k.text('39', 0.07, w / 2 - 0.25, -0.65, 0.045); k.text('40', 0.07, w / 2 - 0.07, -0.76, 0.045);
      k.rounded(0.42, 0.42, 0.07, 0.03, M.steel, -0.08, 0.18, 0.075); k.text('BROADCOM', 0.06, -0.08, 0.2, 0.112, '#3a3f45');
      k.chip(0.3, 0.34, -0.08, -0.28, 'RAM');
      k.chip(0.2, 0.2, 0.22, -0.55, 'USB');
      k.rounded(0.34, 0.26, 0.07, 0.02, M.steel, -0.4, 0.72, 0.075);                 // Wi-Fi shield
      k.box(0.42, 0.3, 0.05, M.steel, -0.05, h / 2 - 0.14, 0.066); k.box(0.3, 0.1, 0.03, M.black, -0.05, h / 2 - 0.01, 0.05);   // SD card slot
      for (const y of [-0.05, -0.48]) { k.box(0.2, 0.26, 0.13, M.steel, -w / 2 + 0.08, y, 0.11); k.box(0.02, 0.2, 0.06, M.black, -w / 2 - 0.025, y, 0.11); }  // HDMI
      k.box(0.18, 0.2, 0.12, M.steel, -w / 2 + 0.07, 0.42, 0.1);                       // power socket
      for (const [x, m] of [[-0.48, M.blue], [-0.02, M.black]]) {                       // two stacks of USB ports
        k.box(0.38, 0.5, 0.42, M.steel, x, -h / 2 + 0.22, 0.25);
        for (const z of [0.15, 0.35]) { k.box(0.3, 0.012, 0.12, M.black, x, -h / 2 - 0.032, z); k.box(0.22, 0.016, 0.035, m, x, -h / 2 - 0.036, z); }
      }
      k.box(0.44, 0.56, 0.38, M.steel, 0.46, -h / 2 + 0.24, 0.23); k.box(0.3, 0.012, 0.22, M.black, 0.46, -h / 2 - 0.042, 0.23);  // network
      k.cap(-0.45, 0.2); k.cap(-0.45, 0.02, 0.05, 0.1); k.smd(0.22, 0.45, 5); k.smd(-0.38, -0.28, 4); k.led(-0.62, 0.92, 0xff2a2a); k.led(-0.62, 0.84, 0x2aff5a);
      k.text('Raspberry Pi 4 Model B', 0.075, -0.1, 0.52, 0.045);
    },
    relay(k, p) {                                       // 3-channel board on the Pi, 1-channel module on a field node
      const { w, h, pins } = p;
      k.board(w, h, 0x12407f, '#2f6ab8');
      for (const name of ['vcc', 'gnd', 'in', 'in1', 'in2', 'in3']) if (pins[name]) { const [x, y] = pins[name]; k.pin(x, y); k.text(name.toUpperCase(), 0.065, x + 0.13, y, 0.045); }
      const channels = pins.no1 ? ['no1', 'no2', 'no3'] : ['no'];
      channels.forEach(name => {
        const [x, y] = pins[name], cube = channels.length === 3 ? { x: 0.1, w: 0.42, h: 0.36 } : { x: 0.02, w: 0.32, h: 0.4 };
        k.rounded(cube.w, cube.h, 0.27, 0.02, mat(0x1c74e8, 0.05, 0.3), cube.x, y, 0.175);
        k.print(cube.w * 0.9, cube.h * 0.88, cube.x, y, 0.312, (c, W, H) => { c.fillStyle = '#eaf2ff'; c.textAlign = 'center'; c.font = `600 ${W * 0.09}px sans-serif`; ['SRD-05VDC-SL-C', '10A 250VAC', '10A 30VDC'].forEach((t, j) => c.fillText(t, W / 2, H * (0.32 + j * 0.24))); });
        k.screw(x, y, 0.09); k.screw(x, y + 0.14, 0.09);
        if (channels.length === 3) { k.screw(x, y - 0.16, 0.09); k.chip(0.11, 0.1, -0.22, y + 0.04); k.led(-0.22, y - 0.1, 0xff3030); k.smd(-0.22, y + 0.17, 2, 0.05); }
      });
      if (pins.com) k.screw(pins.com[0], pins.com[1], 0.09);
      if (channels.length === 1) { k.led(-0.16, 0.12, 0xff3030); k.chip(0.11, 0.1, -0.17, -0.02); }
      k.text(channels.length === 3 ? '3 CHANNEL RELAY' : 'RELAY', 0.07, 0.02, h / 2 - 0.07, 0.045);
    },
    valve(k, p) {                                       // 12 V solenoid valve: coil on top, brass body with threaded ports
      const { w, h, pins } = p;
      for (const s of [-1, 1]) {
        k.rod(0.1, 0.16, M.brass, s * (w / 2 - 0.02), -0.04, 0.12);
        for (let i = 0; i < 4; i++) k.add(new THREE.TorusGeometry(0.102, 0.008, 6, 24), M.brass, s * (w / 2 + 0.05 - i * 0.03), -0.04, 0.12).rotation.y = Math.PI / 2;
        k.add(new THREE.CircleGeometry(0.065, 20), M.black, s * (w / 2 + 0.062), -0.04, 0.12).rotation.y = s * Math.PI / 2;
      }
      k.rounded(w * 0.66, h * 0.55, 0.22, 0.05, M.brass, 0, -0.06, 0.11);
      k.cyl(0.11, 0.06, M.steel, 0, -0.06, 0.25, 6);
      k.rounded(w * 0.62, h * 0.7, 0.22, 0.06, M.black, 0, 0.01, 0.38);
      k.print(w * 0.5, h * 0.4, 0, -0.02, 0.492, (c, W, H) => { c.fillStyle = '#e8e4d8'; c.fillRect(0, 0, W, H); c.fillStyle = '#111'; c.textAlign = 'center'; c.font = `700 ${H * 0.3}px sans-serif`; c.fillText('DC 12V  SOLENOID', W / 2, H * 0.42); c.font = `${H * 0.24}px sans-serif`; c.fillText('G1/2"  N/C  →', W / 2, H * 0.78); });
      for (const name of ['plus', 'minus']) if (pins[name]) { const [x, y] = pins[name]; k.box(0.05, 0.09, 0.1, M.copper, x * 0.8, y, 0.45); }
    },
    supply(k, p) {                                      // metal-cased switching power supply
      const { w, h, pins } = p;
      k.rounded(w, h, 0.26, 0.03, mat(0xb9bec4, 0.85, 0.42), 0, 0, 0.13);
      k.print(w * 0.9, h * 0.9, 0, 0, 0.262, (c, W, H) => {
        c.fillStyle = '#2b2f33'; for (let x = W * 0.55; x < W * 0.97; x += 14) for (let y = H * 0.1; y < H * 0.9; y += 14) c.fillRect(x, y, 7, 7);
        c.fillStyle = '#f4f4f0'; c.fillRect(W * 0.06, H * 0.14, W * 0.42, H * 0.72); c.fillStyle = '#111'; c.font = `700 ${H * 0.17}px sans-serif`;
        c.fillText('S-36-12', W * 0.09, H * 0.34); c.font = `${H * 0.13}px sans-serif`; c.fillText('OUTPUT 12V ⎓ 3A', W * 0.09, H * 0.55); c.fillText('+V          −V', W * 0.09, H * 0.76);
      });
      for (const n of ['plus', 'minus']) k.screw(pins[n][0] * 0.92, pins[n][1], 0.28, M.black);
    },
    fuse(k, p) {                                        // inline holder with a glass fuse
      const { w, h } = p;
      k.rounded(w, h * 0.8, 0.06, 0.04, M.black, 0, 0, 0.03);
      for (const s of [-1, 1]) { k.rod(0.072, w * 0.2, M.steel, s * w * 0.31, 0, 0.13); k.box(0.05, 0.14, 0.12, M.copper, s * w * 0.43, 0, 0.1); }
      k.rod(0.06, w * 0.46, M.glass, 0, 0, 0.13); k.rod(0.008, w * 0.46, M.steel, 0, 0, 0.13);
    },
    estop(k, p) {                                       // yellow enclosure with a red mushroom button
      const { w, h } = p;
      k.rounded(w, h, 0.22, 0.07, M.yellow, 0, 0, 0.11);
      k.cyl(0.19, 0.04, M.steel, 0, 0, 0.24);
      k.cyl(0.09, 0.12, M.black, 0, 0, 0.31);
      k.cyl(0.17, 0.08, M.red, 0, 0, 0.39, 32);
      const dome = k.add(new THREE.SphereGeometry(0.17, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2), M.red, 0, 0, 0.43); dome.rotation.x = Math.PI / 2; dome.scale.y = 0.45;
      k.text('STOP', 0.08, 0, -h / 2 + 0.06, 0.224, '#161616');
      for (const [x, y] of Object.values(p.pins)) k.box(0.07, 0.07, 0.08, M.copper, x, y, 0.08);
    },
    divider(k, p) {                                     // two resistors on a scrap of perfboard
      const { w, h } = p;
      k.board(w, h, 0xa9783f, '#c99a5f');
      for (const [y, bands] of [[0.055, [0x6b3a12, 0x111111, 0xf07b12]], [-0.075, [0xc4171f, 0x111111, 0xf07b12]]]) {
        k.rod(0.008, w * 0.8, M.steel, 0, y, 0.09); k.rod(0.042, w * 0.46, M.tan, 0, y, 0.09);
        bands.concat(0xe0b64a).forEach((c, i) => k.rod(0.044, 0.022, mat(c, i === 3 ? 0.9 : 0, 0.4), -w * 0.16 + i * w * 0.095 + (i === 3 ? 0.03 : 0), y, 0.09));
      }
    },
    flow(k, p) {                                        // YF-S201: black plastic body, threaded ends
      const { w, h } = p;
      const plastic = mat(0x17191c, 0.05, 0.35);
      for (const s of [-1, 1]) { k.rod(0.085, w * 0.26, plastic, s * w * 0.4, -0.02, 0.13); for (let i = 0; i < 4; i++) k.add(new THREE.TorusGeometry(0.087, 0.008, 6, 24), plastic, s * (w * 0.5 - i * 0.03), -0.02, 0.13).rotation.y = Math.PI / 2; }
      k.cyl(0.19, 0.22, plastic, 0, -0.02, 0.13, 32); k.cyl(0.16, 0.05, plastic, 0, -0.02, 0.265, 32);
      for (const [x, y] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) k.cyl(0.022, 0.02, M.steel, x * 0.09, y * 0.09 - 0.02, 0.29);
      k.text('YF-S201  →', 0.06, 0, -0.02, 0.292);
      for (const [x, y] of Object.values(p.pins)) k.box(0.06, 0.06, 0.1, M.black, x, y, 0.1);
    },
    led(k, p) {
      const { w, h } = p;
      k.board(w, h, 0x23272b, '#4a5258');
      k.cyl(0.11, 0.05, M.white, 0, -0.03, 0.065);
      const red = mat(0x35ff6a, 0, 0.1, { emissive: 0x18c247, emissiveIntensity: 0.8, transparent: true, opacity: 0.85 });
      k.cyl(0.085, 0.12, red, 0, -0.03, 0.15); k.add(new THREE.SphereGeometry(0.085, 24, 16), red, 0, -0.03, 0.21);
      for (const [x, y] of Object.values(p.pins)) k.pin(x, y - 0.02);
    },
    solar(k, p) {                                       // framed panel with blue cells
      const { w, h } = p;
      k.rounded(w, h, 0.07, 0.02, M.steel, 0, 0, 0.035);
      k.add(new THREE.PlaneGeometry(w - 0.07, h - 0.07), new THREE.MeshStandardMaterial({ metalness: 0.4, roughness: 0.2, envMap: env, envMapIntensity: 0.35, map: canvas(w, h, (c, W, H) => {
        c.fillStyle = '#d6dde6'; c.fillRect(0, 0, W, H);
        for (let i = 0; i < 6; i++) for (let j = 0; j < 4; j++) { c.fillStyle = `hsl(218,68%,${17 + (i * j) % 5}%)`; c.fillRect(i * W / 6 + 2, j * H / 4 + 2, W / 6 - 4, H / 4 - 4); c.fillStyle = 'rgba(214,221,230,.55)'; for (const f of [0.33, 0.66]) c.fillRect(i * W / 6 + f * W / 6, j * H / 4 + 2, 2, H / 4 - 4); }
      }) }), 0, 0, 0.072);
    },
    ctrl(k, p) {                                        // PWM solar charge controller
      const { w, h } = p;
      k.rounded(w, h, 0.18, 0.05, mat(0x1d3f8f, 0.1, 0.35), 0, 0, 0.09);
      k.print(w * 0.9, h * 0.55, 0, h * 0.14, 0.182, (c, W, H) => {
        c.fillStyle = '#e8edf6'; c.font = `700 ${H * 0.16}px sans-serif`; c.textAlign = 'center'; c.fillText('SOLAR CHARGE CONTROLLER', W / 2, H * 0.18);
        c.fillStyle = '#9fd7a0'; c.fillRect(W * 0.24, H * 0.28, W * 0.52, H * 0.52); c.fillStyle = '#153018'; c.font = `700 ${H * 0.3}px ui-monospace,monospace`; c.fillText('12.8V', W / 2, H * 0.66);
      });
      [-0.28, 0, 0.28].forEach(x => k.cyl(0.04, 0.03, M.grey, x, -h * 0.22, 0.195));
      for (const [x, y] of Object.values(p.pins)) k.screw(x, y * 0.92, 0.12, M.black);
    },
    bat(k, p) {                                         // sealed lead-acid battery
      const { w, h, pins } = p;
      k.rounded(w, h, 0.34, 0.05, mat(0x202329, 0.15, 0.4), 0, 0, 0.17);
      k.rounded(w * 0.96, h * 0.14, 0.04, 0.02, mat(0x2c3037, 0.15, 0.4), 0, h * 0.33, 0.35);
      k.print(w * 0.86, h * 0.54, 0, -h * 0.1, 0.342, (c, W, H) => {
        c.fillStyle = '#f2b51d'; c.fillRect(0, 0, W, H); c.fillStyle = '#111'; c.textAlign = 'center';
        c.font = `800 ${H * 0.34}px sans-serif`; c.fillText('12V  7Ah', W / 2, H * 0.42); c.font = `600 ${H * 0.17}px sans-serif`; c.fillText('SEALED LEAD-ACID BATTERY', W / 2, H * 0.68); c.fillText('NON-SPILLABLE', W / 2, H * 0.88);
      });
      k.cyl(0.055, 0.09, M.red, pins.plus[0], pins.plus[1] - 0.05, 0.38); k.cyl(0.055, 0.09, M.black, pins.minus[0] - 0.08, pins.minus[1], 0.38);
      k.text('+', 0.12, pins.plus[0] - 0.14, pins.plus[1] - 0.06, 0.375, '#ff6a6a');
    },
    buck(k, p) {                                        // LM2596 step-down module
      const { w, h } = p;
      k.board(w, h, 0x174a9c, '#3a74c8');
      k.cyl(0.13, 0.13, M.chip, 0.08, 0.02, 0.105, 24); k.add(new THREE.TorusGeometry(0.085, 0.03, 10, 28), M.copper, 0.08, 0.02, 0.175);
      k.cap(-0.19, 0.11, 0.075, 0.17); k.cap(0.22, -0.16, 0.06, 0.14);
      k.box(0.13, 0.08, 0.1, mat(0x2b7de0, 0.1, 0.4), -0.14, -0.14, 0.09); k.cyl(0.02, 0.01, M.brass, -0.14, -0.14, 0.146);
      k.chip(0.13, 0.11, -0.04, 0.17); k.text('LM2596', 0.06, 0, -h / 2 + 0.04, 0.045);
      for (const [x, y] of Object.values(p.pins)) k.pin(x, y * 0.95);
    },
    esp(k, p) {                                         // ESP32 LoRa board with its small OLED screen
      const { w, h, pins } = p;
      k.board(w, h, 0x141517, '#33383e');
      const rows = Math.floor((h - 0.3) / 0.085);
      for (const s of [-1, 1]) for (let i = 0; i < rows; i++) { const y = -h / 2 + 0.16 + i * 0.085; k.cyl(0.026, 0.005, M.gold, s * (w / 2 - 0.05), y, 0.045); }
      k.box(w * 0.62, h * 0.2, 0.06, M.black, 0, h * 0.16, 0.07);
      k.print(w * 0.56, h * 0.16, 0, h * 0.16, 0.102, (c, W, H) => { c.fillStyle = '#04070c'; c.fillRect(0, 0, W, H); c.fillStyle = '#6fd6ff'; c.font = `700 ${H * 0.28}px ui-monospace,monospace`; c.fillText('LoRa 866.0', W * 0.08, H * 0.42); c.fillText('TERRA-CORE', W * 0.08, H * 0.8); });
      k.rounded(w * 0.46, h * 0.18, 0.07, 0.02, M.steel, 0, -h * 0.12, 0.075); k.text('ESP32', 0.09, 0, -h * 0.12, 0.112, '#2a2e33');
      k.chip(0.16, 0.16, -0.1, -h * 0.31, 'SX1276');
      k.box(0.2, 0.16, 0.09, M.steel, 0, -h / 2 + 0.07, 0.085);                          // USB socket
      k.cyl(0.05, 0.09, M.gold, pins.ant ? pins.ant[0] : 0.2, h / 2 - 0.07, 0.09);        // antenna socket
      k.led(0.22, -h * 0.31, 0x2aff5a); k.smd(0.26, 0.0, 3);
      for (const [name, label] of [['v5', '5V'], ['gnd', 'GND'], ['g32', '32'], ['g33', '33'], ['g13', '13']]) if (pins[name]) { const [x, y] = pins[name]; k.pin(x * 0.9, y); k.text(label, 0.07, x * 0.9 - Math.sign(x) * 0.13, y, 0.05); }
    },
    ant(k, p) {                                         // rubber duck antenna
      const { h } = p;
      k.add(new THREE.CylinderGeometry(0.035, 0.055, h * 0.75, 20), M.black, 0, h * 0.1, 0.08);
      k.add(new THREE.SphereGeometry(0.035, 16, 12), M.black, 0, h * 0.475, 0.08);
      k.add(new THREE.CylinderGeometry(0.06, 0.06, h * 0.12, 8), M.gold, 0, -h * 0.34, 0.08);
      k.add(new THREE.CylinderGeometry(0.04, 0.04, h * 0.1, 16), M.steel, 0, -h * 0.45, 0.08);
    },
    node(k, p) {                                        // a field node: weatherproof box with clear lid, board inside, antenna
      const { w, h } = p;
      k.rounded(w, h, 0.14, 0.06, M.grey, 0, 0, 0.07);
      k.board(w * 0.6, h * 0.66, 0x141517, '#33383e');
      k.g.children.slice(-10).forEach(o => o.position.z += 0.11);
      k.box(w * 0.26, h * 0.3, 0.06, M.steel, -0.04, 0, 0.19); k.led(w * 0.18, h * 0.15, 0x2aff5a);
      k.rounded(w * 0.9, h * 0.86, 0.06, 0.05, M.glass, 0, 0, 0.27);
      for (const [x, y] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) k.cyl(0.025, 0.03, M.steel, x * (w / 2 - 0.05), y * (h / 2 - 0.05), 0.15);
      k.add(new THREE.CylinderGeometry(0.02, 0.03, 0.34, 14), M.black, -w * 0.32, h / 2 + 0.16, 0.07);
    },
    cloud(k, p) {
      const { w, h } = p, white = mat(0xdfe9f7, 0, 0.9);
      [[-0.45, -0.05, 0.22], [-0.18, 0.08, 0.31], [0.15, 0.1, 0.34], [0.45, -0.04, 0.23], [0, -0.1, 0.27]].forEach(([x, y, r]) => k.add(new THREE.SphereGeometry(r, 24, 18), white, x * w * 0.75, y * h, 0.1).scale.z = 0.6);
      k.text('DAILY JOB', 0.11, 0, -0.04, 0.33, '#12305a');
    },
    wx(k, p) {                                          // sun behind a rain cloud
      k.add(new THREE.SphereGeometry(0.15, 24, 18), mat(0xffc52e, 0, 0.5, { emissive: 0xd98a00, emissiveIntensity: 0.7 }), 0.2, 0.08, 0.05);
      const white = mat(0xe6edf5, 0, 0.9);
      [[-0.2, -0.03, 0.13], [-0.04, 0.03, 0.17], [0.13, -0.04, 0.12]].forEach(([x, y, r]) => k.add(new THREE.SphereGeometry(r, 20, 16), white, x, y, 0.16));
      [-0.18, -0.02, 0.13].forEach(x => k.cyl(0.015, 0.1, M.blue, x, -0.19, 0.16).rotation.set(0, 0, 0.35));
    },
    sat(k) { const s = extras.satellite(); s.scale.setScalar(0.1); s.rotation.set(-0.9, 0.3, -1.1); k.g.add(s); },
  };
  // ── inside the satellite (simplified shapes) ──
  const bumps = canvas(1, 1, (c, W, H) => { c.fillStyle = '#808080'; c.fillRect(0, 0, W, H); for (let i = 0; i < 400; i++) { const g = 60 + Math.random() * 140, x = Math.random() * W, y = Math.random() * H; c.fillStyle = `rgba(${g},${g},${g},.45)`; c.beginPath(); c.moveTo(x, y); for (let j = 0; j < 3; j++) c.lineTo(x + (Math.random() - 0.5) * 80, y + (Math.random() - 0.5) * 80); c.fill(); } }, 256);
  bumps.wrapS = bumps.wrapT = THREE.RepeatWrapping;
  const foil = mat(0xd9a441, 1, 0.34, { bumpMap: bumps, bumpScale: 2.5 });
  const unit = (k, w, h, d, m, label) => { k.rounded(w, h, d, 0.05, m, 0, 0, 0); if (label) k.text(label, 0.11, 0, 0, d / 2 + 0.012, '#10202a'); for (const x of [-1, 1]) for (const y of [-1, 1]) k.cyl(0.025, 0.02, M.black, x * (w / 2 - 0.07), y * (h / 2 - 0.07), d / 2 + 0.01); };
  Object.assign(models, {
    shell(k) { k.rounded(2.0, 2.0, 1.3, 0.1, foil, 0, 0, 0); k.box(1.5, 0.06, 0.02, M.steel, 0, 0.55, 0.67); k.box(0.5, 0.9, 0.04, M.white, -0.55, -0.2, 0.67); },
    swing(k) {
      k.rod(0.04, 0.45, M.steel, 1.05, 0, 0);
      [-0.95, -0.2, 0.55].forEach(x => {
        k.box(0.72, 0.8, 0.04, M.black, x, 0, 0);
        k.print(0.69, 0.77, x, 0, 0.025, (c, W, H) => { c.fillStyle = '#c3ccd8'; c.fillRect(0, 0, W, H); for (let i = 0; i < 4; i++) for (let j = 0; j < 9; j++) { c.fillStyle = `hsl(222,64%,${17 + (i + j) % 4}%)`; c.fillRect(i * W / 4 + 2, j * H / 9 + 2, W / 4 - 4, H / 9 - 4); } });
      });
    },
    pcdu(k) { unit(k, 0.8, 0.6, 0.35, mat(0xb9bec4, 0.85, 0.4), 'POWER'); for (let i = 0; i < 4; i++) k.box(0.1, 0.07, 0.1, M.black, -0.24 + i * 0.16, -0.3, 0); },
    sbat(k) { unit(k, 0.8, 0.6, 0.12, mat(0x2a2f36, 0.3, 0.5)); for (let i = 0; i < 5; i++) for (const y of [-0.14, 0.14]) { k.cyl(0.068, 0.3, mat(0x2f7fd0, 0.6, 0.35), -0.28 + i * 0.14, y, 0.17); k.cyl(0.028, 0.03, M.steel, -0.28 + i * 0.14, y, 0.33); } },
    obc(k) { k.board(0.9, 0.7, 0x0f6b39, '#2ea862'); k.chip(0.28, 0.28, -0.1, 0.05, 'CPU'); k.chip(0.16, 0.2, 0.24, 0.12, 'RAM'); k.chip(0.16, 0.14, 0.24, -0.15); k.cap(-0.32, -0.2); k.cap(-0.32, 0.18, 0.05, 0.1); k.smd(-0.05, -0.2, 2); for (let i = 0; i < 9; i++) k.pin(-0.28 + i * 0.07, -0.3); },
    strack(k) { unit(k, 0.8, 0.22, 0.3, mat(0xb9bec4, 0.85, 0.4)); [-0.24, 0, 0.24].forEach(x => { const t = k.add(new THREE.CylinderGeometry(0.11, 0.07, 0.34, 20, 1, true), mat(0x15171a, 0.3, 0.5, { side: THREE.DoubleSide }), x, 0.24, 0); t.rotation.z = -x * 1.2; k.add(new THREE.SphereGeometry(0.055, 16, 10), mat(0x1a2a55, 1, 0.05), x * 1.05, 0.2, 0); }); },
    gps(k) { k.cyl(0.24, 0.08, M.grey, 0, 0, 0, 32); k.cyl(0.19, 0.09, M.white, 0, 0, 0.06, 32); k.add(new THREE.SphereGeometry(0.11, 24, 12), M.white, 0, 0, 0.1).scale.z = 0.5; k.text('GNSS', 0.09, 0, -0.14, 0.11, '#222'); },
    wheels(k) { unit(k, 0.8, 0.7, 0.1, mat(0x6b7078, 0.7, 0.45)); for (const [x, y] of [[-0.2, 0.17], [0.2, 0.17], [-0.2, -0.17], [0.2, -0.17]]) { k.cyl(0.155, 0.13, M.steel, x, y, 0.12, 32); k.add(new THREE.TorusGeometry(0.115, 0.022, 10, 32), M.brass, x, y, 0.19); k.cyl(0.035, 0.05, M.black, x, y, 0.21); } },
    thr(k) { k.add(new THREE.SphereGeometry(0.3, 32, 24), mat(0xcfd3d8, 0.95, 0.28), 0, 0.07, 0); k.add(new THREE.TorusGeometry(0.3, 0.02, 8, 40), M.gold, 0, 0.07, 0); for (const x of [-0.24, -0.08, 0.08, 0.24]) k.add(new THREE.CylinderGeometry(0.03, 0.07, 0.16, 14), mat(0x44464a, 0.8, 0.4), x, -0.32, 0); },
    msi(k) {
      k.rounded(1.2, 0.85, 0.6, 0.07, mat(0xb9bec4, 0.85, 0.42), 0, 0.2, 0);
      const baffle = k.add(new THREE.CylinderGeometry(0.33, 0.43, 0.55, 36, 1, true), mat(0x0c0d10, 0.4, 0.5, { side: THREE.DoubleSide }), 0.05, -0.45, 0.05);
      k.add(new THREE.TorusGeometry(0.43, 0.025, 8, 40), M.steel, 0.05, -0.725, 0.05).rotation.x = Math.PI / 2;
      for (const [x, y, r] of [[-0.3, 0.25, 0.16], [0.05, 0.3, 0.12], [0.35, 0.18, 0.14]]) { k.cyl(r + 0.03, 0.03, M.black, x, y, 0.31); k.cyl(r, 0.04, mat(0x9fc4ff, 1, 0.04), x, y, 0.33, 36); }
      k.text('3 MIRRORS', 0.09, 0, 0.55, 0.32, '#10202a');
    },
    vnir(k) { k.board(0.7, 0.55, 0x3a2f10, '#a07f2a'); k.box(0.56, 0.14, 0.07, M.black, 0, 0.04, 0.07); ['#2b6cff', '#2fbf4a', '#e2342b', '#8a1030'].forEach((c, i) => k.box(0.52, 0.022, 0.012, mat(c, 0.2, 0.2, { emissive: c, emissiveIntensity: 0.5 }), 0, 0.085 - i * 0.03, 0.11)); k.text('B2 B3 B4 B8', 0.065, 0, -0.14, 0.045); },
    swir(k) { k.board(0.7, 0.55, 0x2a1638, '#7a4aa0'); k.box(0.56, 0.14, 0.07, M.black, 0, 0.04, 0.07); ['#7a1010', '#4a0a0a'].forEach((c, i) => k.box(0.52, 0.03, 0.012, mat(c, 0.2, 0.2, { emissive: c, emissiveIntensity: 0.6 }), 0, 0.065 - i * 0.05, 0.11)); k.cyl(0.05, 0.08, M.copper, 0.24, 0.2, 0.08); k.text('B10 B11 B12', 0.065, 0, -0.14, 0.045); },
    mem(k) { unit(k, 0.7, 0.55, 0.3, mat(0x3a4048, 0.5, 0.45)); for (let i = 0; i < 3; i++) { k.box(0.14, 0.24, 0.05, M.chip, -0.18 + i * 0.18, 0, 0.175); for (let j = 0; j < 5; j++) k.box(0.18, 0.012, 0.012, M.steel, -0.18 + i * 0.18, -0.09 + j * 0.045, 0.158); } },
    xband(k) { const dish = k.add(new THREE.SphereGeometry(0.34, 32, 16, 0, Math.PI * 2, 0, Math.PI / 3), mat(0xdfe3e8, 0.8, 0.35, { side: THREE.DoubleSide }), 0, 0, 0.3); dish.rotation.x = -Math.PI / 2; k.cyl(0.025, 0.24, M.steel, 0, 0, 0.1); k.add(new THREE.ConeGeometry(0.07, 0.11, 16), M.gold, 0, 0, 0.24).rotation.x = -Math.PI / 2; k.cyl(0.12, 0.06, M.grey, 0, 0, -0.02); },
  });

  Object.assign(models, {
    csm(k) { k.add(new THREE.TorusGeometry(0.3, 0.06, 12, 40), mat(0x8a9096, 0.9, 0.35), 0, 0, 0); k.cyl(0.25, 0.03, mat(0x0b0c0f, 0.5, 0.4), 0, 0, -0.03, 40); const lid = k.box(0.5, 0.2, 0.04, M.white, 0, 0.14, 0.07); lid.rotation.x = -0.5; k.rod(0.03, 0.14, M.steel, -0.38, 0, 0); k.box(0.14, 0.18, 0.14, M.black, -0.46, 0, 0); },
    mirrors(k) { k.rounded(0.95, 0.6, 0.06, 0.05, mat(0x3a4048, 0.6, 0.45), 0, 0, -0.05); for (const [x, y, r] of [[-0.27, 0.02, 0.17], [0.07, 0.1, 0.11], [0.3, -0.07, 0.14]]) { k.add(new THREE.TorusGeometry(r, 0.02, 8, 36), M.gold, x, y, 0.03); k.add(new THREE.CircleGeometry(r, 36), mat(0xdde8ff, 1, 0.03), x, y, 0.025); } },
    split(k) { k.rounded(0.55, 0.55, 0.05, 0.04, mat(0x6b7078, 0.7, 0.4), 0, 0, -0.04); const glass = k.box(0.42, 0.42, 0.06, mat(0x7fc8ff, 0.3, 0.05, { transparent: true, opacity: 0.55 }), 0, 0, 0.06); glass.rotation.y = 0.5; k.box(0.012, 0.56, 0.012, mat(0xffe066, 0, 0.3, { emissive: 0xffe066, emissiveIntensity: 0.8 }), -0.02, 0, 0.1).rotation.z = 0.79; },
    rad(k) { k.box(0.75, 0.6, 0.04, mat(0xe9edf2, 0.35, 0.3), 0, 0, 0); for (let i = 0; i < 9; i++) k.box(0.02, 0.56, 0.05, mat(0xaeb6c0, 0.8, 0.35), -0.32 + i * 0.08, 0, 0.04); k.rod(0.025, 0.85, M.copper, 0, -0.2, 0.08); },
    vcu(k) { unit(k, 0.75, 0.55, 0.25, mat(0x2f4a5a, 0.55, 0.45)); for (let i = 0; i < 6; i++) k.box(0.045, 0.3, 0.06, M.steel, -0.2 + i * 0.08, 0.04, 0.15); for (const x of [-0.22, 0, 0.22]) k.box(0.13, 0.07, 0.07, M.gold, x, -0.22, 0.13); },
    laser(k) { unit(k, 0.6, 0.35, 0.3, mat(0xb9bec4, 0.85, 0.4)); k.cyl(0.21, 0.28, mat(0x15171a, 0.4, 0.4), 0, 0.28, 0.08, 36); k.add(new THREE.CircleGeometry(0.16, 36), mat(0x7a1030, 0.9, 0.08, { emissive: 0x3a0010 }), 0, 0.28, 0.225); },
    sband(k) { k.cyl(0.22, 0.05, mat(0x8a9096, 0.9, 0.4), 0, -0.22, 0, 32); k.add(new THREE.CylinderGeometry(0.035, 0.035, 0.5, 12), M.steel, 0, 0.04, 0.02); for (let i = 0; i < 6; i++) { const t = k.add(new THREE.TorusGeometry(0.1 - i * 0.008, 0.014, 8, 28), M.gold, 0, -0.12 + i * 0.075, 0.02); t.rotation.x = Math.PI / 2 - 0.25; } k.add(new THREE.SphereGeometry(0.05, 16, 10), M.white, 0, 0.32, 0.02); },
    rmu(k) { unit(k, 0.6, 0.55, 0.25, mat(0x8d949c, 0.8, 0.4), 'GYRO'); for (const [x, y] of [[-0.15, 0.15], [0.15, 0.15]]) { k.cyl(0.09, 0.06, M.steel, x, y, 0.16); k.add(new THREE.TorusGeometry(0.06, 0.012, 8, 24), M.copper, x, y, 0.2); } },
    fss(k) { for (const x of [-0.22, 0.22]) { k.rounded(0.34, 0.34, 0.16, 0.05, mat(0xc7ccd2, 0.85, 0.35), x, 0, 0); k.cyl(0.11, 0.04, M.black, x, 0, 0.1); k.add(new THREE.SphereGeometry(0.07, 20, 12), mat(0x2a3a70, 1, 0.05), x, 0, 0.1); } },
    mag(k) { k.box(0.34, 0.3, 0.2, mat(0x30343a, 0.5, 0.5), -0.2, 0, 0); k.rod(0.035, 0.55, M.steel, 0.2, 0, 0); k.box(0.2, 0.2, 0.2, M.gold, 0.52, 0, 0); k.text('MAG', 0.08, -0.2, 0, 0.112); },
    mtq(k) { [[0.14, 0], [-0.14, 0]].forEach(([y]) => { k.rod(0.05, 0.85, mat(0x50555c, 0.8, 0.4), 0, y, 0); for (let i = 0; i < 16; i++) { const t = k.add(new THREE.TorusGeometry(0.066, 0.016, 8, 20), M.copper, -0.3 + i * 0.04, y, 0); t.rotation.y = Math.PI / 2; } for (const x of [-0.44, 0.44]) k.box(0.05, 0.16, 0.16, M.black, x, y, 0); }); },
    sadm(k) { k.cyl(0.25, 0.18, mat(0xb9bec4, 0.85, 0.4), 0, 0, 0, 36); k.add(new THREE.TorusGeometry(0.19, 0.035, 10, 36), M.gold, 0, 0, 0.1); k.cyl(0.09, 0.1, M.black, 0, 0, 0.13); k.rod(0.05, 0.3, M.steel, -0.36, 0, 0); k.box(0.1, 0.22, 0.14, M.black, 0.28, 0, 0); },
  });

  const TYPE = { v1: 'valve', v2: 'valve', v3: 'valve', valve: 'valve', modem: 'esp', n1: 'node', n2: 'node', n3: 'node' };

  /** How far above the board each part's terminals sit, so wires start on the terminal and not inside it. */
  const HEIGHT = { pi: 0.16, relay: 0.16, valve: 0.5, v1: 0.5, v2: 0.5, v3: 0.5, supply: 0.34, fuse: 0.14, estop: 0.12, divider: 0.09, flow: 0.15, led: 0.15,
                   solar: 0.08, ctrl: 0.18, bat: 0.43, buck: 0.16, esp: 0.16, ant: 0.08, sat: 0.1, wx: 0.15, cloud: 0.2, modem: 0.16, n1: 0.2, n2: 0.2, n3: 0.2 };

  return {
    height: id => HEIGHT[id] ?? 0.1,
    /** One satellite unit, centred on its own origin, for the pull-apart view. */
    unit(id) { const g = new THREE.Group(), k = kit(g); k.g = g; models[id](k, { w: 1, h: 1, pins: {} }); return g; },
    build(part, kind) {
      const g = new THREE.Group(), k = kit(g); k.g = g;
      const type = TYPE[part.id] || part.id;
      // in the System view the Pi is drawn lying down and smaller; same model, turned and scaled to fit
      if (type === 'pi' && kind === 'system') { models.pi(k, { w: 1.55, h: 2.35, pins: {} }); g.rotation.z = Math.PI / 2; g.scale.setScalar(Math.min(part.w / 2.35, part.h / 1.55)); }
      else if (type === 'esp' && part.id === 'modem') { models.esp(k, { w: 0.85, h: 1.6, pins: {} }); g.rotation.z = -Math.PI / 2; g.scale.setScalar(Math.min(part.w / 1.6, part.h / 0.85)); }
      else models[type](k, part);
      g.position.set(part.x, part.y, 0);
      return g;
    },
  };
}
