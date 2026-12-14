// 3D farm models for the NDVI map, crop health and water views. Every size, colour and level comes from
// the satellite picture or the model's numbers; the shapes themselves are drawings.
import * as THREE from 'three';

export function fieldFactory(label) {
  let seed = 7;
  const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
  const std = o => new THREE.MeshStandardMaterial(Object.assign({ roughness: 0.85, metalness: 0 }, o));
  function texture(w, h, draw) {
    const c = document.createElement('canvas'); c.width = w; c.height = h; draw(c.getContext('2d'), w, h);
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
  }
  const speckle = (x, w, h, base, n, light) => {
    x.fillStyle = base; x.fillRect(0, 0, w, h);
    for (let i = 0; i < n; i++) { x.fillStyle = rnd() < 0.5 ? `rgba(0,0,0,${rnd() * 0.25})` : `rgba(255,230,190,${rnd() * light})`; const r = 0.6 + rnd() * 2.6; x.beginPath(); x.arc(rnd() * w, rnd() * h, r, 0, 7); x.fill(); }
  };
  const soil = (base, light = 0.18) => std({ map: texture(256, 256, (x, w, h) => speckle(x, w, h, base, 2600, light)) });
  const side = () => std({ map: texture(256, 256, (x, w, h) => {
    speckle(x, w, h, '#6b4a30', 1800, 0.15);
    x.fillStyle = 'rgba(30,18,8,.45)'; x.fillRect(0, 0, w, h * 0.22);                 // dark topsoil
    x.fillStyle = 'rgba(190,140,90,.28)'; x.fillRect(0, h * 0.68, w, h * 0.32);       // paler subsoil
    for (let i = 0; i < 60; i++) { x.fillStyle = `rgba(200,190,170,${0.25 + rnd() * 0.4})`; x.beginPath(); x.ellipse(rnd() * w, h * 0.4 + rnd() * h * 0.6, 2 + rnd() * 5, 2 + rnd() * 3, rnd() * 3, 0, 7); x.fill(); }
  }) });
  const block = (w, h, d, sideMat, topMat) => new THREE.Mesh(new THREE.BoxGeometry(w, h, d), [sideMat, sideMat, topMat, sideMat, sideMat, sideMat]);

  // ── plants ──
  const leafMap = texture(64, 256, (x, w, h) => {
    x.fillStyle = '#d9d9d9'; x.fillRect(0, 0, w, h); x.strokeStyle = '#ffffff'; x.lineWidth = 3; x.beginPath(); x.moveTo(w / 2, 0); x.lineTo(w / 2, h); x.stroke();
    x.lineWidth = 1; x.strokeStyle = 'rgba(255,255,255,.6)'; for (let y = 0; y < h; y += 18) for (const s of [-1, 1]) { x.beginPath(); x.moveTo(w / 2, y); x.lineTo(w / 2 + s * w / 2, y - 22); x.stroke(); }
  });
  function leafGeometry(droop) {
    const g = new THREE.PlaneGeometry(1, 1, 2, 8), p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const u = p.getY(i) + 0.5, x = p.getX(i) * 0.3 * Math.max(0.06, Math.sin(Math.PI * Math.min(0.96, u * 0.85 + 0.1)));
      p.setXYZ(i, x, u * 0.85 - droop * u * u * 0.95, u * 0.75 + Math.abs(x) * 0.25);
    }
    g.computeVertexNormals(); return g;
  }
  /** One InstancedMesh of leaves and one of stems for all the plants of a plot. */
  function plants(spots, ndvi, ndmi) {
    const g = new THREE.Group(), v = clamp((ndvi - 0.15) / 0.6), droop = clamp((0.2 - (ndmi ?? 0.1)) / 0.3, 0.1, 0.9);
    const size = 0.1 + v * 0.17, leaves = 3 + Math.round(v * 8), o = new THREE.Object3D(), color = new THREE.Color();
    const leaf = new THREE.InstancedMesh(leafGeometry(droop), std({ map: leafMap, side: THREE.DoubleSide, roughness: 0.6 }), spots.length * leaves);
    const stem = new THREE.InstancedMesh(new THREE.CylinderGeometry(0.008, 0.012, 1, 6), std({ color: 0x5c7a32 }), spots.length);
    spots.forEach(([x, z], i) => {
      const s = size * (0.8 + rnd() * 0.4), tall = s * 1.1, turn = rnd() * 6.3;
      o.position.set(x, tall / 2, z); o.rotation.set(0, 0, 0); o.scale.set(1, tall, 1); o.updateMatrix(); stem.setMatrixAt(i, o.matrix);
      for (let k = 0; k < leaves; k++) {
        o.position.set(x, tall * (0.15 + 0.85 * k / leaves), z); o.rotation.set(0, turn + k * 2.4, 0);
        o.scale.setScalar(s * (1.15 - 0.45 * k / leaves)); o.updateMatrix(); leaf.setMatrixAt(i * leaves + k, o.matrix);
        // yellow-brown when weak, deep green when strong
        leaf.setColorAt(i * leaves + k, color.setHSL(0.11 + v * 0.19 + (rnd() - 0.5) * 0.02, 0.65, 0.42 - v * 0.14 + rnd() * 0.06));
      }
    });
    g.add(stem, leaf); return g;
  }
  const grid = (cols, rows, w, d) => Array.from({ length: cols * rows }, (_, i) => [((i % cols) / (cols - 1) - 0.5) * w + (rnd() - 0.5) * 0.04, (Math.floor(i / cols) / (rows - 1) - 0.5) * d + (rnd() - 0.5) * 0.04]);
  const put = (g, obj, x, y, z) => { obj.position.set(x, y, z); g.add(obj); return obj; };

  // ── crop health: one plot per zone ──
  function cropPlots(zones) {
    const g = new THREE.Group(), n = zones.length;
    zones.forEach((z, i) => {
      const plot = put(g, new THREE.Group(), (i - (n - 1) / 2) * 1.55, -0.3, 0);
      const top = std({ map: texture(256, 256, (x, w, h) => { speckle(x, w, h, '#5a3d27', 2400, 0.2); for (let f = 0; f < 5; f++) { x.fillStyle = 'rgba(0,0,0,.28)'; x.fillRect(f * w / 5, 0, w / 16, h); x.fillStyle = 'rgba(255,215,160,.14)'; x.fillRect(f * w / 5 + w / 10, 0, w / 18, h); } }) });
      put(plot, block(1.3, 0.34, 1.6, side(), top), 0, -0.17, 0);
      plot.add(plants(grid(5, 7, 1.04, 1.34), z.ndvi, z.ndmi));
      put(plot, label(z.name, '#dfffee', 0.13), 0, 1.0, 0);
      put(plot, label(z.status, z.color, 0.15), 0, 0.82, 0);
      put(plot, label(`NDVI ${z.ndvi.toFixed(2)}`, '#9fd8c0', 0.12), 0, -0.52, 0.82);
    });
    return g;
  }

  // ── water: the root zone cut open ──
  function waterDrop(color) {
    const pts = Array.from({ length: 25 }, (_, i) => { const a = i / 24 * Math.PI; return new THREE.Vector2(Math.sin(a) * 0.12 * Math.sin(a / 2), -Math.cos(a) * 0.15); });
    const m = new THREE.Mesh(new THREE.LatheGeometry(pts, 32), std({ color, roughness: 0.15, metalness: 0.2, emissive: color, emissiveIntensity: 0.25 }));
    m.rotation.z = Math.PI; return m;                                                   // point up
  }
  function soilTanks(zones) {
    const g = new THREE.Group(), n = zones.length, H = 1.25, W = 1.0, D = 0.8;
    const wet = soil('#2b3f52', 0.1), dry = soil('#b08a5c', 0.3), crust = soil('#7a5a3a', 0.2);
    zones.forEach((z, i) => {
      const plot = put(g, new THREE.Group(), (i - (n - 1) / 2) * 1.6, -0.02, 0);
      const h = clamp(z.left) * H, floor = -H;
      if (h > 0.005) put(plot, block(W, h, D, wet, wet), 0, floor + h / 2, 0);
      if (H - h > 0.005) put(plot, block(W, H - h, D, dry, crust), 0, floor + h + (H - h) / 2, 0);
      // water-level line, glass gauge and the level at which watering starts
      put(plot, new THREE.Mesh(new THREE.BoxGeometry(W + 0.02, 0.018, 0.012), new THREE.MeshBasicMaterial({ color: 0x5fc8ff })), 0, floor + h, D / 2 + 0.008);
      const gx = W / 2 + 0.13;
      put(plot, new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.07, H, 24, 1, true), std({ color: 0xcfefff, transparent: true, opacity: 0.22, roughness: 0.05, side: THREE.DoubleSide, depthWrite: false })), gx, floor + H / 2, D / 2 - 0.07);
      put(plot, new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.055, Math.max(h, 0.012), 24), std({ color: 0x2f9fe8, emissive: 0x0d4a80, roughness: 0.2 })), gx, floor + Math.max(h, 0.012) / 2, D / 2 - 0.07);
      for (let k = 0; k < 9; k++) put(plot, new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.02, 0.012), new THREE.MeshBasicMaterial({ color: 0xffb432 })), -W / 2 + 0.06 + k * (W - 0.12) / 8, floor + clamp(z.line) * H, D / 2 + 0.01);
      // crop on top, roots down the cut face, drip line along the row
      const spots = grid(4, 3, W - 0.22, D - 0.24);
      plot.add(plants(spots, z.ndvi ?? 0.4, z.ndmi));
      for (let r = 0; r < 4; r++) {
        const x = -W / 2 + 0.17 + r * (W - 0.34) / 3;
        for (const [dx, deep, t] of [[0, 0.85, 0.008], [-0.13, 0.5, 0.0045], [0.12, 0.62, 0.0045]]) {
          const curve = new THREE.CatmullRomCurve3([new THREE.Vector3(x, 0, D / 2 + 0.012), new THREE.Vector3(x + dx * 0.5 + (rnd() - 0.5) * 0.06, -deep * H * 0.5, D / 2 + 0.014), new THREE.Vector3(x + dx, -deep * H, D / 2 + 0.012)]);
          plot.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 16, t, 5), std({ color: 0xd2b98a })));
        }
      }
      for (const zz of [-0.14, 0.14]) { const pipe = put(plot, new THREE.Mesh(new THREE.CylinderGeometry(0.016, 0.016, W + 0.1, 10), std({ color: 0x0d0e10, roughness: 0.4 })), 0, 0.02, zz); pipe.rotation.z = Math.PI / 2; }
      put(plot, waterDrop(z.irrigate ? 0xffb432 : 0x52c2d8), 0, 0.62, 0);
      put(plot, label(z.verdict, z.irrigate ? '#ffb432' : '#7fd8ee', 0.14), 0, 0.92, 0);
      put(plot, label(z.name, '#dfffee', 0.13), 0, floor - 0.18, D / 2);
      put(plot, label(`${Math.round(clamp(z.left) * 100)}% water left`, '#8fd4ff', 0.12), 0, floor - 0.36, D / 2);
    });
    return g;
  }

  // ── NDVI: the satellite picture as a piece of land ──
  const RDYLGN = ['a50026', 'd73027', 'f46d43', 'fdae61', 'fee08b', 'ffffbf', 'd9ef8b', 'a6d96a', '66bd63', '1a9850', '006837'].map(h => [0, 2, 4].map(i => parseInt(h.substr(i, 2), 16)));
  const LUT = Array.from({ length: 101 }, (_, i) => { const t = i / 10, a = Math.min(9, Math.floor(t)), f = t - a; return RDYLGN[a].map((c, k) => c + (RDYLGN[a + 1][k] - c) * f); });
  const ndviOf = (r, g, b) => {                                  // undo the pipeline's colour scale (RdYlGn, -0.2 to 0.8)
    let best = 0, err = 1e9;
    LUT.forEach((c, i) => { const e = (c[0] - r) ** 2 + (c[1] - g) ** 2 + (c[2] - b) ** 2; if (e < err) { err = e; best = i; } });
    return -0.2 + best / 100;
  };
  const LAND = [[-0.2, '#35617d'], [0.02, '#8b8780'], [0.18, '#c4a477'], [0.3, '#c9b765'], [0.42, '#8fae3f'], [0.55, '#3f8a2c'], [0.8, '#0e4a1a']].map(([v, c]) => [v, new THREE.Color(c)]);
  const landColor = (v, out) => { let i = 0; while (i < LAND.length - 2 && v > LAND[i + 1][0]) i++; return out.copy(LAND[i][1]).lerp(LAND[i + 1][1], clamp((v - LAND[i][0]) / (LAND[i + 1][0] - LAND[i][0]))); };

  function terrain(image) {
    const N = 201, S = 3.6, c = document.createElement('canvas'); c.width = c.height = N;
    const x = c.getContext('2d'); x.drawImage(image, 0, 0, N, N);
    const px = x.getImageData(0, 0, N, N).data, v = new Float32Array(N * N);
    for (let i = 0; i < N * N; i++) v[i] = ndviOf(px[i * 4], px[i * 4 + 1], px[i * 4 + 2]);
    const at = (i, j) => v[clamp(j, 0, N - 1) * N + clamp(i, 0, N - 1)];
    const high = (i, j) => { let s = 0; for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) s += at(i + a, j + b); return 0.04 + clamp(s / 9, 0, 0.8) * 0.17; };

    const g = new THREE.Group(), col = new THREE.Color();
    const M = 402, ground = texture(M, M, ctx => {                  // the ground colour keeps every pixel of the picture
      ctx.drawImage(image, 0, 0, M, M); const img = ctx.getImageData(0, 0, M, M), d = img.data, seen = new Map();
      for (let i = 0; i < d.length; i += 4) {
        const key = (d[i] >> 2) << 12 | (d[i + 1] >> 2) << 6 | d[i + 2] >> 2;
        let n = seen.get(key); if (n === undefined) seen.set(key, n = ndviOf(d[i], d[i + 1], d[i + 2]));
        landColor(n, col).convertLinearToSRGB(); const k = 0.94 + rnd() * 0.12;
        d[i] = col.r * 255 * k; d[i + 1] = col.g * 255 * k; d[i + 2] = col.b * 255 * k;
      }
      ctx.putImageData(img, 0, 0);
    });
    const geo = new THREE.PlaneGeometry(S, S, N - 1, N - 1); geo.rotateX(-Math.PI / 2);
    const p = geo.attributes.position;
    for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) p.setY(j * N + i, high(i, j));
    geo.computeVertexNormals();
    g.add(new THREE.Mesh(geo, std({ map: ground, emissive: 0xffffff, emissiveMap: ground, emissiveIntensity: 0.18 })));
    // walls under the four edges, so the land reads as a solid block
    const wall = side(), edge = (from, to) => {
      const pos = [], uv = [], index = [];
      for (let k = 0; k < N; k++) {
        const i = from[0] + (to[0] - from[0]) * k / (N - 1), j = from[1] + (to[1] - from[1]) * k / (N - 1), wx = (i / (N - 1) - 0.5) * S, wz = (j / (N - 1) - 0.5) * S;
        pos.push(wx, high(i, j), wz, wx, -0.35, wz); uv.push(k / (N - 1) * 3, 1, k / (N - 1) * 3, 0);
        if (k) { const a = (k - 1) * 2; index.push(a, a + 1, a + 2, a + 2, a + 1, a + 3); }
      }
      const e = new THREE.BufferGeometry(); e.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); e.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2)); e.setIndex(index); e.computeVertexNormals();
      g.add(new THREE.Mesh(e, wall));
    };
    wall.side = THREE.DoubleSide; wall.map.wrapS = THREE.RepeatWrapping;
    edge([0, 0], [N - 1, 0]); edge([N - 1, 0], [N - 1, N - 1]); edge([N - 1, N - 1], [0, N - 1]); edge([0, N - 1], [0, 0]);
    // tufts where the satellite sees strong growth
    const spots = [];
    for (let j = 1; j < N - 1; j += 3) for (let i = 1; i < N - 1; i += 3) if (at(i, j) > 0.55) spots.push([i, j, at(i, j)]);
    const tuft = new THREE.InstancedMesh(new THREE.IcosahedronGeometry(1, 1), std({ flatShading: true }), spots.length), o = new THREE.Object3D();
    spots.forEach(([i, j, val], k) => {
      const r = 0.01 + clamp((val - 0.55) / 0.25) * 0.016;
      o.position.set((i / (N - 1) - 0.5) * S + (rnd() - 0.5) * 0.02, high(i, j) + r * 0.6, (j / (N - 1) - 0.5) * S + (rnd() - 0.5) * 0.02);
      o.scale.set(r, r * (1 + rnd() * 0.6), r); o.rotation.y = rnd() * 6; o.updateMatrix(); tuft.setMatrixAt(k, o.matrix);
      tuft.setColorAt(k, col.setHSL(0.29 + rnd() * 0.04, 0.55, 0.16 + rnd() * 0.1));
    });
    g.add(tuft);
    const mid = high((N - 1) / 2, (N - 1) / 2);
    put(g, new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.45, 8), new THREE.MeshBasicMaterial({ color: 0xffb432 })), 0, mid + 0.22, 0);
    put(g, new THREE.Mesh(new THREE.SphereGeometry(0.045, 20, 14), new THREE.MeshBasicMaterial({ color: 0xffb432 })), 0, mid + 0.47, 0);
    put(g, label('FARM', '#ffd58a', 0.16), 0, mid + 0.65, 0);
    // colour key along the front edge
    LAND.slice(1).forEach(([, c2], k) => put(g, new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.07, 0.1), std({ color: c2 })), -0.75 + k * 0.3, -0.45, S / 2 + 0.15));
    put(g, label('bare ground', '#d8c39a', 0.12), -1.3, -0.45, S / 2 + 0.15);
    put(g, label('thick plants', '#9fe08a', 0.12), 1.3, -0.45, S / 2 + 0.15);
    g.position.y = -0.1;
    return g;
  }

  return { cropPlots, soilTanks, terrain };
}
