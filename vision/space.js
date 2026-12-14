// Realistic Earth and Sentinel-2 satellites for vision.html.
// Earth pictures: NASA Blue Marble / Black Marble via the three-globe package. Orbits: live public data from CelesTrak.
import * as THREE from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const IMG = 'https://cdn.jsdelivr.net/npm/three-globe@2.31.0/example/img/';
const CLOUDS = 'https://cdn.jsdelivr.net/gh/mrdoob/three.js@r160/examples/textures/planets/earth_clouds_1024.png';
export const R = 1.5;
const KM = R / 6371;

export function stars() {                                    // decoration only
  const n = 2500, pos = new Float32Array(n * 3), col = new Float32Array(n * 3), v = new THREE.Vector3();
  for (let i = 0; i < n; i++) {
    v.randomDirection().multiplyScalar(60).toArray(pos, i * 3);
    const b = 0.25 + Math.random() ** 3 * 0.75;
    col.set([b, b, b * (0.9 + Math.random() * 0.2)], i * 3);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('color', new THREE.BufferAttribute(col, 3));
  return new THREE.Points(g, new THREE.PointsMaterial({ size: 1.4, sizeAttenuation: false, vertexColors: true }));
}

export function earth(renderer) {
  const loader = new THREE.TextureLoader(), aniso = renderer.capabilities.getMaxAnisotropy();
  const tex = (url, colour) => { const t = loader.load(url); if (colour) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = aniso; return t; };
  const group = new THREE.Group();
  const sun = new THREE.Vector3(0.55, 0.3, 0.78).normalize();   // fixed to the viewer, so the farm side is always readable
  const ground = new THREE.Mesh(new THREE.SphereGeometry(R, 128, 96), new THREE.ShaderMaterial({
    uniforms: { day: { value: tex(IMG + 'earth-blue-marble.jpg', true) }, night: { value: tex(IMG + 'earth-night.jpg', true) },
                water: { value: tex(IMG + 'earth-water.png') }, height: { value: tex(IMG + 'earth-topology.png') }, sun: { value: sun } },
    vertexShader: `varying vec2 vUv; varying vec3 vN; varying vec3 vP;
      void main(){ vUv = uv; vN = normalize(normalMatrix * normal); vec4 p = modelViewMatrix * vec4(position, 1.0); vP = p.xyz; gl_Position = projectionMatrix * p; }`,
    fragmentShader: `uniform sampler2D day, night, water, height; uniform vec3 sun; varying vec2 vUv; varying vec3 vN; varying vec3 vP;
      void main(){
        vec3 n = normalize(vN), v = normalize(-vP);
        vec2 px = vec2(1.0 / 2048.0, 1.0 / 1024.0);
        float h = texture2D(height, vUv).r;
        float relief = (h - texture2D(height, vUv + vec2(px.x, -px.y)).r) * 2.2;   // mountains catch the light
        float d = dot(n, sun), lit = smoothstep(-0.12, 0.3, d);
        vec3 base = texture2D(day, vUv).rgb;
        float sea = texture2D(water, vUv).r;
        vec3 c = base * (0.08 + 1.25 * max(d + relief * (1.0 - sea), 0.0));
        c += vec3(0.55, 0.65, 0.75) * sea * pow(max(dot(reflect(-sun, n), v), 0.0), 28.0) * 0.55;   // sun glint on the sea
        c = mix(texture2D(night, vUv).rgb * 1.3 + base * 0.015, c, lit);
        c += vec3(0.12, 0.32, 0.8) * pow(1.0 - max(dot(n, v), 0.0), 3.0) * (0.15 + lit);            // blue haze at the edge
        gl_FragColor = vec4(c, 1.0);
        #include <colorspace_fragment>
      }`,
  }));
  ground.rotation.y = -Math.PI / 2;                            // lines the picture up with real longitude
  const cloudMap = tex(CLOUDS, true);
  const clouds = new THREE.Mesh(new THREE.SphereGeometry(R * 1.006, 96, 72), new THREE.ShaderMaterial({
    uniforms: { map: { value: cloudMap }, sun: { value: sun } }, transparent: true, depthWrite: false,
    vertexShader: `varying vec2 vUv; varying vec3 vN; void main(){ vUv = uv; vN = normalize(normalMatrix * normal); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform sampler2D map; uniform vec3 sun; varying vec2 vUv; varying vec3 vN;
      void main(){ vec4 t = texture2D(map, vUv); float d = max(dot(normalize(vN), sun), 0.0);
        gl_FragColor = vec4(vec3(0.05 + d), t.a * t.r * 0.55);
        #include <colorspace_fragment>
      }`,
  }));
  const air = new THREE.Mesh(new THREE.SphereGeometry(R * 1.09, 96, 72), new THREE.ShaderMaterial({
    side: THREE.BackSide, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, uniforms: { sun: { value: sun } },
    vertexShader: `varying vec3 vN; varying vec3 vP; void main(){ vN = normalize(normalMatrix * normal); vec4 p = modelViewMatrix * vec4(position, 1.0); vP = p.xyz; gl_Position = projectionMatrix * p; }`,
    fragmentShader: `uniform vec3 sun; varying vec3 vN; varying vec3 vP;
      void main(){ vec3 n = normalize(vN); float d = clamp(-dot(n, normalize(-vP)) / 0.4, 0.0, 1.0);
        float a = pow(d, 2.6) * (0.35 + 0.65 * smoothstep(-0.5, 0.6, dot(-n, -sun) * -1.0 + 0.4));
        gl_FragColor = vec4(0.25, 0.55, 1.0, a * 0.9); }`,
  }));
  group.add(ground, clouds, air);
  return group;
}

// ── Sentinel-2 model: gold foil body, one three-panel solar wing on a boom, the MSI camera facing the ground ──
function canvasTex(w, h, draw) {
  const c = document.createElement('canvas'); c.width = w; c.height = h; draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; return t;
}
export function satelliteFactory(renderer) {
  const env = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
  const crinkle = canvasTex(256, 256, (x, w, h) => {          // creases of the insulation foil
    x.fillStyle = '#808080'; x.fillRect(0, 0, w, h);
    for (let i = 0; i < 420; i++) {
      const g = 60 + Math.random() * 140, px = Math.random() * w, py = Math.random() * h;
      x.fillStyle = `rgba(${g},${g},${g},.45)`; x.beginPath(); x.moveTo(px, py);
      for (let k = 0; k < 3; k++) x.lineTo(px + (Math.random() - 0.5) * 70, py + (Math.random() - 0.5) * 70);
      x.fill();
    }
  });
  const cells = canvasTex(512, 512, (x, w, h) => {
    x.fillStyle = '#b9c2cc'; x.fillRect(0, 0, w, h);
    for (let i = 0; i < 8; i++) for (let j = 0; j < 14; j++) {
      x.fillStyle = `hsl(222,62%,${13 + Math.random() * 5}%)`; x.fillRect(i * w / 8 + 2, j * h / 14 + 2, w / 8 - 3, h / 14 - 3);
      x.fillStyle = 'rgba(200,215,235,.25)'; x.fillRect(i * w / 8 + w / 24, j * h / 14 + 2, 1, h / 14 - 3); x.fillRect(i * w / 8 + w / 12, j * h / 14 + 2, 1, h / 14 - 3);
    }
  });
  const mat = o => new THREE.MeshStandardMaterial(Object.assign({ envMap: env }, o));
  const gold = mat({ color: 0xd9a441, metalness: 1, roughness: 0.34, bumpMap: crinkle, bumpScale: 6 });
  const silver = mat({ color: 0xc9ced4, metalness: 0.9, roughness: 0.4, bumpMap: crinkle, bumpScale: 3 });
  const white = mat({ color: 0xe8e8e2, metalness: 0.1, roughness: 0.6 });
  const black = mat({ color: 0x0c0d10, metalness: 0.4, roughness: 0.5 });
  const glass = mat({ color: 0x1a2a55, metalness: 1, roughness: 0.05 });
  cells.colorSpace = THREE.SRGBColorSpace;
  const cell = new THREE.MeshBasicMaterial({ map: cells, side: THREE.DoubleSide });   // unlit, so the blue cells show from every angle
  const back = mat({ color: 0x2a2a2e, metalness: 0.3, roughness: 0.7 });

  return function make() {                                     // x = flight direction, y = wing side, z = towards the ground
    const s = new THREE.Group();
    const add = (geo, m, x, y, z, rx = 0, ry = 0, rz = 0) => { const o = new THREE.Mesh(geo, m); o.position.set(x, y, z); o.rotation.set(rx, ry, rz); s.add(o); return o; };
    const box = (a, b, c) => new THREE.BoxGeometry(a, b, c), cyl = (a, b, h, n = 24) => new THREE.CylinderGeometry(a, b, h, n);
    add(box(2.6, 1.8, 2.0), gold, 0, 0, 0);
    add(box(2.64, 1.84, 0.08), silver, 0, 0, -1.0);
    add(box(0.9, 1.2, 0.05), white, -0.6, 0, -1.07);
    add(box(0.06, 1.3, 1.4), white, -1.33, 0, 0);               // radiator
    // MSI camera: housing, open baffle and lens on the ground-facing side
    add(box(1.5, 1.4, 0.55), silver, 0.35, 0, 1.28);
    add(cyl(0.48, 0.55, 0.55), black, 0.55, 0, 1.75, Math.PI / 2);
    add(new THREE.TorusGeometry(0.48, 0.04, 8, 32), silver, 0.55, 0, 2.03);
    add(new THREE.CircleGeometry(0.34, 32), glass, 0.55, 0, 2.035);
    // star trackers, antennas, laser terminal, thrusters
    for (const y of [-0.5, 0, 0.5]) { add(cyl(0.11, 0.13, 0.4), black, 0.85, y, -1.25, Math.PI / 2 + y * 0.6); }
    add(cyl(0.02, 0.02, 0.7, 8), silver, -0.95, 0.55, 1.35, Math.PI / 2);
    add(new THREE.ConeGeometry(0.2, 0.22, 20, 1, true), white, -0.95, 0.55, 1.75, -Math.PI / 2);
    add(new THREE.SphereGeometry(0.2, 20, 12), white, -0.9, -0.5, 1.15);
    add(cyl(0.14, 0.14, 0.2), black, -0.9, -0.5, 1.33, Math.PI / 2);
    for (const [y, z] of [[-0.6, -0.6], [0.6, -0.6], [-0.6, 0.6], [0.6, 0.6]]) add(cyl(0.05, 0.1, 0.18, 10), back, -1.42, y, z, 0, 0, -Math.PI / 2);
    // solar wing: boom, yoke, three hinged panels
    add(cyl(0.06, 0.06, 1.1, 10), silver, 0, 1.45, 0);
    add(box(1.0, 0.08, 0.08), silver, 0, 1.98, 0);
    const wing = new THREE.Group(); wing.position.set(0, 2.05, 0); wing.rotation.y = -0.35; s.add(wing);
    for (let i = 0; i < 3; i++) {
      const y = 0.75 + i * 1.52;
      const frame = new THREE.Mesh(box(2.2, 1.45, 0.05), back); frame.position.set(0, y, 0);
      const face = new THREE.Mesh(new THREE.PlaneGeometry(2.14, 1.39), cell); face.position.set(0, y, -0.045); face.rotation.y = Math.PI;
      const face2 = face.clone(); face2.position.z = 0.045; face2.rotation.y = 0;
      wing.add(frame, face, face2);
    }
    return s;
  };
}

// ── live orbits ──
const TLE_URL = 'https://celestrak.org/NORAD/elements/gp.php?NAME=SENTINEL-2&FORMAT=TLE';
export async function liveOrbits() {
  const lib = await import('https://cdn.jsdelivr.net/npm/satellite.js@5.0.0/+esm');
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem('agrisat-tle')); } catch (e) { /* private window */ }
  if (!saved || Date.now() - saved.t > 6 * 36e5) {             // CelesTrak asks not to be queried often
    try {
      const r = await fetch(TLE_URL); const text = await r.text();
      if (!r.ok || !/^1 /m.test(text)) throw new Error('no orbit data');
      saved = { t: Date.now(), text };
      try { localStorage.setItem('agrisat-tle', JSON.stringify(saved)); } catch (e) { /* not saved */ }
    } catch (e) { if (!saved) throw e; }
  }
  const lines = saved.text.split('\n').map(l => l.trim()).filter(Boolean), sats = [];
  for (let i = 0; i + 2 < lines.length; i += 3) sats.push({ name: lines[i], rec: lib.twoline2satrec(lines[i + 1], lines[i + 2]) });
  // Earth-fixed km -> scene: longitude 0 is +z, north is +y
  const scene = e => new THREE.Vector3(e.y * KM, e.z * KM, e.x * KM);
  return {
    fetched: new Date(saved.t),
    sats: sats.map(({ name, rec }) => ({
      name, periodMin: 2 * Math.PI / rec.no,
      at(date) {
        const pv = lib.propagate(rec, date); if (!pv.position) return null;
        const g = lib.gstime(date), geo = lib.eciToGeodetic(pv.position, g);
        return { pos: scene(lib.eciToEcf(pv.position, g)), lat: lib.degreesLat(geo.latitude), lng: lib.degreesLong(geo.longitude), alt: geo.height,
                 ahead: scene(lib.eciToEcf(lib.propagate(rec, new Date(+date + 20000)).position, g)) };
      },
      ring(date) {                                             // one whole orbit, drawn as it lies over the Earth right now
        const g = lib.gstime(date), period = 2 * Math.PI / rec.no * 60000, pts = [];
        for (let k = 0; k <= 180; k++) { const pv = lib.propagate(rec, new Date(+date + period * k / 180)); if (pv.position) pts.push(scene(lib.eciToEcf(pv.position, g))); }
        return pts;
      },
    })),
  };
}
