/* AgriSat farmer core — geometry, Sentinel-2 NDVI and Sentinel-1 radar (STAC + COG, in the browser), soil estimate, FAO-56 balance.
 * UMD: works in the browser (window.AgriCore) and in Node (tests/test_farmer_core.js). No network code here
 * except via the fetch / GeoTIFF objects passed in. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.AgriCore = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  const DEG = Math.PI / 180;

  // ───────────────────────── geometry ─────────────────────────
  function centroid(pts) {
    let la = 0, ln = 0;
    pts.forEach(p => { la += p[0]; ln += p[1]; });
    return [la / pts.length, ln / pts.length];
  }
  function bbox(pts) {
    const la = pts.map(p => p[0]), ln = pts.map(p => p[1]);
    return [Math.min(...ln), Math.min(...la), Math.max(...ln), Math.max(...la)];   // [w,s,e,n]
  }
  // local equirectangular metres about the centroid (accurate to <0.1% at farm scale)
  function toLocalM(pts) {
    const [la0, ln0] = centroid(pts), kx = 111320 * Math.cos(la0 * DEG), ky = 110574;
    return pts.map(p => [(p[1] - ln0) * kx, (p[0] - la0) * ky]);
  }
  function polygonAreaM2(pts) {
    const m = toLocalM(pts); let a = 0;
    for (let i = 0; i < m.length; i++) { const j = (i + 1) % m.length; a += m[i][0] * m[j][1] - m[j][0] * m[i][1]; }
    return Math.abs(a) / 2;
  }
  function squareFromArea(lat, lng, ha) {            // pin + area -> square plot (clearly an approximation)
    const half = Math.sqrt(ha * 10000) / 2, dLat = half / 110574, dLng = half / (111320 * Math.cos(lat * DEG));
    return [[lat - dLat, lng - dLng], [lat - dLat, lng + dLng], [lat + dLat, lng + dLng], [lat + dLat, lng - dLng]];
  }
  function pointInPolygon(x, y, poly) {
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const xi = poly[i][0], yi = poly[i][1], xj = poly[j][0], yj = poly[j][1];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  function distToSegment(px, py, a, b) {
    const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
    let t = l2 ? ((px - a[0]) * dx + (py - a[1]) * dy) / l2 : 0; t = Math.max(0, Math.min(1, t));
    return Math.hypot(px - (a[0] + t * dx), py - (a[1] + t * dy));
  }
  function distToEdges(x, y, poly) {
    let d = Infinity;
    for (let i = 0; i < poly.length; i++) d = Math.min(d, distToSegment(x, y, poly[i], poly[(i + 1) % poly.length]));
    return d;
  }

  // ───────────────────────── UTM (WGS84, Krüger series) ─────────────────────────
  function utmZone(lng) { return Math.floor((lng + 180) / 6) + 1; }
  function toUTM(lat, lng, zone) {
    const a = 6378137, f = 1 / 298.257223563, k0 = 0.9996, n = f / (2 - f);
    const A = a / (1 + n) * (1 + n * n / 4 + n ** 4 / 64);
    const al = [0, n / 2 - 2 * n * n / 3 + 5 * n ** 3 / 16, 13 * n * n / 48 - 3 * n ** 3 / 5, 61 * n ** 3 / 240];
    const lam = (lng - ((zone - 1) * 6 - 180 + 3)) * DEG, phi = lat * DEG, s = Math.sin(phi);
    const q = Math.atanh(s) - 2 * Math.sqrt(n) / (1 + n) * Math.atanh(2 * Math.sqrt(n) / (1 + n) * s);
    const t = Math.sinh(q), xi = Math.atan2(t, Math.cos(lam)), eta = Math.atanh(Math.sin(lam) / Math.sqrt(1 + t * t));
    let E = eta, N = xi;
    for (let j = 1; j <= 3; j++) { E += al[j] * Math.cos(2 * j * xi) * Math.sinh(2 * j * eta); N += al[j] * Math.sin(2 * j * xi) * Math.cosh(2 * j * eta); }
    return [500000 + k0 * A * E, (lat < 0 ? 1e7 : 0) + k0 * A * N];
  }

  function fromUTM(E, N, zone) {                     // inverse of toUTM (northern hemisphere), returns [lat, lng]
    const a = 6378137, f = 1 / 298.257223563, k0 = 0.9996, n = f / (2 - f);
    const A = a / (1 + n) * (1 + n * n / 4 + n ** 4 / 64);
    const be = [0, n / 2 - 2 * n * n / 3 + 37 * n ** 3 / 96, n * n / 48 + n ** 3 / 15, 17 * n ** 3 / 480];
    const de = [0, 2 * n - 2 * n * n / 3 - 2 * n ** 3, 7 * n * n / 3 - 8 * n ** 3 / 5, 56 * n ** 3 / 15];
    const xi = N / (k0 * A), eta = (E - 500000) / (k0 * A);
    let xi0 = xi, eta0 = eta;
    for (let j = 1; j <= 3; j++) { xi0 -= be[j] * Math.sin(2 * j * xi) * Math.cosh(2 * j * eta); eta0 -= be[j] * Math.cos(2 * j * xi) * Math.sinh(2 * j * eta); }
    const chi = Math.asin(Math.sin(xi0) / Math.cosh(eta0));
    let phi = chi; for (let j = 1; j <= 3; j++) phi += de[j] * Math.sin(2 * j * chi);
    const lam0 = ((zone - 1) * 6 - 180 + 3) * DEG, lam = lam0 + Math.atan2(Math.sinh(eta0), Math.cos(xi0));
    return [phi / DEG, lam / DEG];
  }

  /** 10 m pixel centres (in UTM metres) inside the farm, >= shrinkM from the boundary (headland/road pixels).
   *  Falls back to no shrink when too few pixels remain. Returns {pixels, shrunk, zone}. */
  function farmPixels(pts, zone, opts) {
    const o = Object.assign({ res: 10, shrink: 10, minPixels: 8 }, opts || {});
    const poly = pts.map(p => toUTM(p[0], p[1], zone));
    const xs = poly.map(p => p[0]), ys = poly.map(p => p[1]);
    const x0 = Math.floor(Math.min(...xs) / o.res) * o.res, x1 = Math.max(...xs), y0 = Math.floor(Math.min(...ys) / o.res) * o.res, y1 = Math.max(...ys);
    const all = [], inner = [];
    for (let x = x0 + o.res / 2; x <= x1; x += o.res) for (let y = y0 + o.res / 2; y <= y1; y += o.res) {
      if (!pointInPolygon(x, y, poly)) continue;
      all.push([x, y]);
      if (distToEdges(x, y, poly) >= o.shrink) inner.push([x, y]);
    }
    if (inner.length >= o.minPixels) return { pixels: inner, all, shrunk: true, zone, total: all.length };
    return { pixels: all, all, shrunk: false, zone, total: all.length };
  }

  // ───────────────────────── Sentinel-2 via STAC + COG ─────────────────────────
  const STAC = 'https://earth-search.aws.element84.com/v1/search';
  async function searchScenes(bboxLL, days, maxCloud, fetchFn) {
    const end = new Date(), start = new Date(end.getTime() - days * 864e5);
    const body = { collections: ['sentinel-2-l2a'], bbox: bboxLL, limit: 40,
      datetime: start.toISOString().slice(0, 10) + 'T00:00:00Z/' + end.toISOString().slice(0, 10) + 'T23:59:59Z',
      sortby: [{ field: 'properties.datetime', direction: 'desc' }], query: { 'eo:cloud_cover': { lt: maxCloud } } };
    const r = await fetchFn(STAC, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error('STAC ' + r.status);
    return (await r.json()).features || [];
  }
  function readSample(img, window) { return img.readRasters({ window, interleave: false, samples: [0] }); }

  /** Median NDVI over the farm's valid pixels in one scene (SCL-masked, reflectance offset applied as EE "HARMONIZED"). */
  async function sceneNdvi(feature, farm, GeoTIFF) {
    const a = feature.assets, epsg = feature.properties['proj:epsg'] || parseInt(String(feature.properties['proj:code'] || '').replace(/^EPSG:/i, ''), 10);   // Planetary Computer moved from proj:epsg to proj:code (projection extension v2)
    if (!a.red || !a.nir || !a.scl) return null;
    if (epsg !== 32600 + farm.zone) {                      // scene tile in another UTM zone: re-project pixels
      farm = Object.assign({}, farm); farm.reproject = epsg - 32600;
    }
    const zone = farm.reproject || farm.zone;
    const pts = farm.latlngs;                              // re-derive the pixel grid in the scene's own zone
    const fp = farmPixels(pts, zone, farm.opts); const px = fp.pixels;
    if (!px.length) return null;
    const open = async (asset) => { const t = await GeoTIFF.fromUrl(asset.href); const img = await t.getImage(); return img; };
    const [red, nir, scl] = await Promise.all([open(a.red), open(a.nir), open(a.scl)]);
    const allPx = fp.all, used = new Set(px.map(p => p[0] + ',' + p[1]));
    const xs = allPx.map(p => p[0]), ys = allPx.map(p => p[1]);
    const bb = [Math.min(...xs) - 10, Math.min(...ys) - 10, Math.max(...xs) + 10, Math.max(...ys) + 10];
    const win = (img) => {
      const [ox, oy] = img.getOrigin(), [rx, ry] = img.getResolution();
      const x0 = Math.floor((bb[0] - ox) / rx), x1 = Math.ceil((bb[2] - ox) / rx);
      const y0 = Math.floor((bb[3] - oy) / ry), y1 = Math.ceil((bb[1] - oy) / ry);
      return { ox, oy, rx, ry, x0, y0, x1, y1, w: img.getWidth(), h: img.getHeight() };
    };
    const wr = win(red), wn = win(nir), ws = win(scl);
    if (wr.x0 < 0 || wr.y0 < 0 || wr.x1 > wr.w || wr.y1 > wr.h) return null;   // farm not fully inside this tile
    const [R, N, S] = await Promise.all([
      red.readRasters({ window: [wr.x0, wr.y0, wr.x1, wr.y1], samples: [0] }),
      nir.readRasters({ window: [wn.x0, wn.y0, wn.x1, wn.y1], samples: [0] }),
      scl.readRasters({ window: [ws.x0, ws.y0, ws.x1, ws.y1], samples: [0] })]);
    const rb = feature.assets.red['raster:bands'] ? feature.assets.red['raster:bands'][0] : null;
    const nb = feature.assets.nir['raster:bands'] ? feature.assets.nir['raster:bands'][0] : null;
    // Earth Search COGs flagged boa_offset_applied already contain the -1000 DN shift (the raster:bands offset of -0.1 must NOT be
    // applied again — verified against Earth Engine S2_SR_HARMONIZED: mean |dNDVI| 0.02 vs 0.56 when applied twice).
    const applied = feature.properties['earthsearch:boa_offset_applied'] === true;
    const offR = applied ? 0 : (rb && rb.offset !== undefined ? rb.offset : (feature.properties.datetime >= '2022-01-25' ? -0.1 : 0)), sclR = rb && rb.scale ? rb.scale : 1e-4;
    const offN = applied ? 0 : (nb && nb.offset !== undefined ? nb.offset : offR), sclN = nb && nb.scale ? nb.scale : sclR;
    const at = (arr, w, i, j) => arr[0][j * (w.x1 - w.x0) + i];
    // dense grid over the farm's bounding box: v = NDVI*100 (int), null outside the farm; f: 0 clear+used, 1 clear but edge pixel (not used), 2 cloud/no data
    const cx0 = Math.min(...xs), cy0 = Math.max(...ys), cols = Math.round((Math.max(...xs) - cx0) / 10) + 1, rows = Math.round((cy0 - Math.min(...ys)) / 10) + 1;
    const gv = new Array(cols * rows).fill(null), gf = new Array(cols * rows).fill(0), nRef = new Array(cols * rows).fill(null);
    const vals = []; let cloudy = 0;
    for (const [x, y] of allPx) {
      const i = Math.floor((x - wr.ox) / wr.rx) - wr.x0, j = Math.floor((y - wr.oy) / wr.ry) - wr.y0;
      const k = Math.floor((x - wn.ox) / wn.rx) - wn.x0, l = Math.floor((y - wn.oy) / wn.ry) - wn.y0;
      const m = Math.floor((x - ws.ox) / ws.rx) - ws.x0, n = Math.floor((y - ws.oy) / ws.ry) - ws.y0;
      const gi = Math.round((cy0 - y) / 10) * cols + Math.round((x - cx0) / 10), isUsed = used.has(x + ',' + y);
      const sc = at(S, ws, m, n);
      if (sc === 3 || sc === 8 || sc === 9 || sc === 10 || sc === 11 || sc === 0) { cloudy++; gf[gi] = 2; continue; }   // shadow, cloud, cirrus, snow, no data
      const dr = at(R, wr, i, j), dn = at(N, wn, k, l);
      if (!dr || !dn) { gf[gi] = 2; continue; }
      const r1 = Math.max(0, dr * sclR + offR), n1 = Math.max(0, dn * sclN + offN);   // like EE HARMONIZED: reflectance never below 0
      if (r1 + n1 <= 0) { gf[gi] = 2; continue; }
      const nd = Math.max(-1, Math.min(1, (n1 - r1) / (n1 + r1)));
      gv[gi] = Math.round(nd * 100); gf[gi] = isUsed ? 0 : 1; nRef[gi] = n1;
      if (isUsed) vals.push(nd);
    }
    const grid = { zone, x0: cx0, y0: cy0, cols, rows, v: gv, f: gf };
    const date = feature.properties.datetime.slice(0, 10);
    // ── NDMI = (B8 - B11)/(B8 + B11) and NDRE = (B8A - B5)/(B8A + B5) (AgriSat multi-index model). B8 is 10 m; B11, B8A and B5 are 20 m and are
    //    resampled to the 10 m pixel by nearest neighbour. Same cloud mask. Optional: if these bands cannot be read, NDVI is still returned. ──
    let ndmi = null, ndre = null, nm = 0, nr = 0;
    if (vals.length) try {
      const A2 = feature.assets, want = { swir: A2.swir16, nir8a: A2.nir08, re1: A2.rededge1 };
      const have = Object.keys(want).filter(k => want[k]);
      const bands = {};
      await Promise.all(have.map(async k => {
        const img = await open(want[k]), w = win(img);
        if (w.x0 < 0 || w.y0 < 0 || w.x1 > w.w || w.y1 > w.h) return;
        const rb2 = want[k]['raster:bands'] ? want[k]['raster:bands'][0] : null;
        bands[k] = { w, ras: await img.readRasters({ window: [w.x0, w.y0, w.x1, w.y1], samples: [0] }),
          off: applied ? 0 : (rb2 && rb2.offset !== undefined ? rb2.offset : (feature.properties.datetime >= '2022-01-25' ? -0.1 : 0)), scl: rb2 && rb2.scale ? rb2.scale : 1e-4 };
      }));
      const refl = (b, x, y) => { const i = Math.floor((x - b.w.ox) / b.w.rx) - b.w.x0, j = Math.floor((y - b.w.oy) / b.w.ry) - b.w.y0, d = b.ras[0][j * (b.w.x1 - b.w.x0) + i]; return d ? Math.max(0, d * b.scl + b.off) : null; };
      const gm = bands.swir ? new Array(cols * rows).fill(null) : null, gr = (bands.nir8a && bands.re1) ? new Array(cols * rows).fill(null) : null;
      const vm = [], vr = [];
      for (const [x, y] of allPx) {
        const gi = Math.round((cy0 - y) / 10) * cols + Math.round((x - cx0) / 10);
        if (gf[gi] === 2 || nRef[gi] === null) continue;
        if (gm) { const s1 = refl(bands.swir, x, y); if (s1 !== null && nRef[gi] + s1 > 0) { const q = Math.max(-1, Math.min(1, (nRef[gi] - s1) / (nRef[gi] + s1))); gm[gi] = Math.round(q * 100); if (used.has(x + ',' + y)) vm.push(q); } }
        if (gr) { const a1 = refl(bands.nir8a, x, y), r1 = refl(bands.re1, x, y); if (a1 !== null && r1 !== null && a1 + r1 > 0) { const q = Math.max(-1, Math.min(1, (a1 - r1) / (a1 + r1))); gr[gi] = Math.round(q * 100); if (used.has(x + ',' + y)) vr.push(q); } }
      }
      const med = arr => { arr.sort((p, q) => p - q); return arr[Math.floor(arr.length / 2)]; };
      if (vm.length >= 3) { ndmi = med(vm); nm = vm.length; grid.vm = gm; }
      if (vr.length >= 3) { ndre = med(vr); nr = vr.length; grid.vr = gr; }
    } catch (e) { /* optional bands: keep NDVI */ }
    if (!vals.length) return { date, ndvi: null, ndmi: null, ndre: null, n: 0, cloudy, total: px.length, grid };
    vals.sort((p, q) => p - q);
    return { date, ndvi: vals[Math.floor(vals.length / 2)], ndmi, ndre, nm, nr, n: vals.length, cloudy, total: px.length, shrunk: fp.shrunk, grid };
  }

  /** Clean-scene NDVI series (newest first, one value per date). Only tiles that fully cover the farm are read, and
   *  scenes are read in parallel batches so a phone gets the answer in seconds, not minutes. */
  async function ndviSeries(latlngs, GeoTIFF, fetchFn, opts) {
    const o = Object.assign({ days: 45, maxCloud: 70, maxScenes: 3, minPixels: 8, concurrency: 3 }, opts || {});
    const zone = utmZone(centroid(latlngs)[1]);
    const bb = bbox(latlngs);
    const covers = (f) => !f.bbox || (f.bbox[0] <= bb[0] && f.bbox[1] <= bb[1] && f.bbox[2] >= bb[2] && f.bbox[3] >= bb[3]);
    const feats = (await searchScenes(bb, o.days, o.maxCloud, fetchFn)).filter(covers);
    const seenDate = new Set(), cand = [];
    for (const f of feats) { const d = f.properties.datetime.slice(0, 10); if (!seenDate.has(d)) { seenDate.add(d); cand.push(f); } }   // one tile per date
    const out = [];
    for (let i = 0; i < cand.length && out.length < o.maxScenes; i += o.concurrency) {
      const batch = cand.slice(i, i + o.concurrency);
      const res = await Promise.all(batch.map(f => sceneNdvi(f, { zone, latlngs, opts: { minPixels: o.minPixels } }, GeoTIFF).catch(() => null)));
      res.forEach(r => { if (r && r.ndvi !== null && r.n >= o.minPixels) out.push(r); });
    }
    return out.sort((p, q) => (p.date < q.date ? 1 : -1)).slice(0, o.maxScenes);
  }


  // ───────────────────────── Sentinel-1 radar (sees through cloud) ─────────────────────────
  // Microsoft Planetary Computer "sentinel-1-rtc": terrain-corrected radar backscatter (gamma0, linear power, 10 m), VV + VH.
  // Radar is not blocked by cloud, so it keeps reporting on the crop in the monsoon weeks when optical pictures are missing.
  // It is a CHECK on the crop, not a trigger: it does not change the irrigation decision (that relation is not calibrated here).
  const RADAR_STAC = 'https://planetarycomputer.microsoft.com/api/stac/v1/search';
  const RADAR_TOKEN = 'https://planetarycomputer.microsoft.com/api/sas/v1/token/sentinel-1-rtc';   // one short-lived read token for the whole collection (not one signing call per file)
  let radarTok = null;                                    // {promise, until}: the in-flight request is shared, so parallel passes ask once
  const resetRadarToken = () => { radarTok = null; };
  function radarToken(fetchFn) {
    if (radarTok && radarTok.until > Date.now() + 60e3) return radarTok.promise;
    const entry = { until: Date.now() + 10 * 60e3 };
    entry.promise = (async () => {
      const r = await fetchFn(RADAR_TOKEN);
      if (!r.ok) throw new Error('radar token ' + r.status);
      const j = await r.json();
      if (!j.token) throw new Error('radar token missing');
      if (j['msft:expiry']) entry.until = new Date(j['msft:expiry']).getTime();
      return j.token;
    })();
    radarTok = entry;
    entry.promise.catch(() => { if (radarTok === entry) radarTok = null; });   // a failure is not remembered
    return entry.promise;
  }
  const signed = async (href, fetchFn) => href + (href.indexOf('?') < 0 ? '?' : '&') + await radarToken(fetchFn);
  const RADAR_MIN_NOISE_DB = 0.7;    // never call a VH change smaller than this a real change
  const RADAR_ENL = 5;               // effective number of looks of one 10 m Sentinel-1 IW pixel (about 4-5)
  const RADAR_RELIABLE_PIXELS = 16;  // fewer averaged pixels than this: the picture is noisy (small field)
  /** Size of a VH change (dB) that could still be speckle: about 2 standard deviations of the difference of two passes, each averaged over n pixels. */
  const radarNoiseDb = n => Math.max(RADAR_MIN_NOISE_DB, 2 * Math.SQRT2 * 4.34 / Math.sqrt(RADAR_ENL * Math.max(1, n)));
  const RADAR_BRIDGE_DAYS = 10;      // optical picture older than this: say so, and lean on radar to show what the crop is doing
  const toDb = v => 10 * Math.log10(v);
  const radarRvi = (vv, vh) => 4 * vh / (vv + vh);   // Radar Vegetation Index on linear power: ~0 bare and smooth, towards 1 with dense plant material
  const daysBetween = (a, b) => Math.round((new Date(b + 'T00:00:00Z') - new Date(a + 'T00:00:00Z')) / 864e5);

  async function searchRadar(bboxLL, days, fetchFn, limit) {
    const end = new Date(), start = new Date(end.getTime() - days * 864e5);
    const body = { collections: ['sentinel-1-rtc'], bbox: bboxLL, limit: limit || 50,
      datetime: start.toISOString().slice(0, 10) + 'T00:00:00Z/' + end.toISOString().slice(0, 10) + 'T23:59:59Z',
      sortby: [{ field: 'datetime', direction: 'desc' }] };
    const r = await fetchFn(RADAR_STAC, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error('radar STAC ' + r.status);
    return ((await r.json()).features || []).filter(f => f.assets && f.assets.vv && f.assets.vh && (!f.properties['sar:instrument_mode'] || f.properties['sar:instrument_mode'] === 'IW'));
  }

  /** Mean VV / VH backscatter over the farm's pixels in one radar pass (linear power averaged first, then converted to dB). */
  async function sceneRadar(feature, farm, GeoTIFF, fetchFn) {
    const a = feature.assets, epsg = feature.properties['proj:epsg'] || parseInt(String(feature.properties['proj:code'] || '').replace(/^EPSG:/i, ''), 10);   // Planetary Computer: proj:code (projection extension v2)
    if (!a.vv || !a.vh || !epsg || epsg < 32601 || epsg > 32660) return null;
    const fp = farmPixels(farm.latlngs, epsg - 32600, farm.opts), px = fp.pixels;
    if (!px.length) return null;
    const open = async asset => (await GeoTIFF.fromUrl(await signed(asset.href, fetchFn))).getImage();
    const [vvI, vhI] = await Promise.all([open(a.vv), open(a.vh)]);
    const xs = fp.all.map(p => p[0]), ys = fp.all.map(p => p[1]);
    const bb = [Math.min(...xs) - 10, Math.min(...ys) - 10, Math.max(...xs) + 10, Math.max(...ys) + 10];
    const win = img => {
      const [ox, oy] = img.getOrigin(), [rx, ry] = img.getResolution();
      return { ox, oy, rx, ry, x0: Math.floor((bb[0] - ox) / rx), x1: Math.ceil((bb[2] - ox) / rx), y0: Math.floor((bb[3] - oy) / ry), y1: Math.ceil((bb[1] - oy) / ry), w: img.getWidth(), h: img.getHeight() };
    };
    const wv = win(vvI), wh = win(vhI);
    if (wv.x0 < 0 || wv.y0 < 0 || wv.x1 > wv.w || wv.y1 > wv.h) return null;             // farm not fully inside this strip
    const [VV, VH] = await Promise.all([
      vvI.readRasters({ window: [wv.x0, wv.y0, wv.x1, wv.y1], samples: [0] }),
      vhI.readRasters({ window: [wh.x0, wh.y0, wh.x1, wh.y1], samples: [0] })]);
    let sv = 0, sh = 0, n = 0;
    for (const [x, y] of px) {
      const i = Math.floor((x - wv.ox) / wv.rx) - wv.x0, j = Math.floor((y - wv.oy) / wv.ry) - wv.y0;
      const k = Math.floor((x - wh.ox) / wh.rx) - wh.x0, l = Math.floor((y - wh.oy) / wh.ry) - wh.y0;
      const v = VV[0][j * (wv.x1 - wv.x0) + i], h = VH[0][l * (wh.x1 - wh.x0) + k];
      if (!(v > 0 && v < 3 && h > 0 && h < 3)) continue;                                  // nodata / impossible values
      sv += v; sh += h; n++;
    }
    if (!n || n < 0.8 * px.length) return null;                                          // farm only partly inside this pass
    const vv = sv / n, vh = sh / n;
    return { date: feature.properties.datetime.slice(0, 10), orbit: feature.properties['sat:orbit_state'] || null, rel: feature.properties['sat:relative_orbit'] || null,
             vvDb: toDb(vv), vhDb: toDb(vh), crossDb: toDb(vh) - toDb(vv), rvi: radarRvi(vv, vh), n, shrunk: fp.shrunk };
  }

  /** Radar passes over the farm (newest first, one per date). Only passes of ONE orbit track are used, so each pass looks at the farm
   *  from the same angle and the numbers can be compared with each other. */
  async function radarSeries(latlngs, GeoTIFF, fetchFn, opts) {
    const o = Object.assign({ days: 60, maxScenes: 4, minPixels: 4, concurrency: 2, limit: 50, skip: null }, opts || {});
    const bb = bbox(latlngs);
    const feats = await searchRadar(bb, o.days, fetchFn, o.limit);          // no bbox pre-filter: frame boxes are loose, the pixel checks in sceneRadar decide coverage
    const groups = {};
    feats.forEach(f => { const k = (f.properties['sat:orbit_state'] || '?') + '|' + (f.properties['sat:relative_orbit'] || '?'); (groups[k] = groups[k] || []).push(f); });
    const best = Object.values(groups).sort((p, q) => q.length - p.length || (q[0].properties.datetime > p[0].properties.datetime ? 1 : -1))[0] || [];
    const seen = new Set(), cand = [];
    best.forEach(f => { const d = f.properties.datetime.slice(0, 10); if (!seen.has(d) && !(o.skip && o.skip.has(d))) { seen.add(d); cand.push(f); } });
    const out = [];
    for (let i = 0; i < cand.length && out.length < o.maxScenes; i += o.concurrency) {
      const res = await Promise.all(cand.slice(i, i + o.concurrency).map(f => sceneRadar(f, { latlngs, opts: { minPixels: 8 } }, GeoTIFF, fetchFn).catch(() => null)));
      res.forEach(r => { if (r && r.n >= o.minPixels) out.push(r); });
    }
    return out.sort((p, q) => (p.date < q.date ? 1 : -1)).slice(0, o.maxScenes);
  }

  /** Newest radar pass against this field's own earlier passes. dir: 'up' | 'down' | 'flat' (change inside the noise band). Needs >= 2 passes. */
  function radarTrend(series) {
    const v = (series || []).filter(s => s && s.vhDb != null && isFinite(s.vhDb)).slice().sort((a, b) => (a.date < b.date ? -1 : 1));
    if (v.length < 2) return null;
    const last = v[v.length - 1], prev = v.slice(Math.max(0, v.length - 3), -1);
    const base = prev.reduce((t, s) => t + s.vhDb, 0) / prev.length, rb = prev.reduce((t, s) => t + (s.rvi || 0), 0) / prev.length, d = last.vhDb - base;
    const nMin = Math.min(...[last].concat(prev).map(s => s.n || 1)), noise = radarNoiseDb(nMin);
    return { date: last.date, vhDb: last.vhDb, vvDb: last.vvDb, rvi: last.rvi, base, delta: d, rviDelta: last.rvi == null ? null : last.rvi - rb,
             dir: d > noise ? 'up' : d < -noise ? 'down' : 'flat', noiseDb: noise, reliable: nMin >= RADAR_RELIABLE_PIXELS, pixels: nMin, n: v.length, since: prev[0].date };
  }

  /** How the radar fills the gap left by cloud: ages of the newest clear optical picture and the newest radar pass. */
  function radarBridge(radar, optical, todayISO) {
    const rs = (radar || []).filter(s => s && s.date).slice().sort((a, b) => (a.date < b.date ? 1 : -1));
    const os = (optical || []).filter(s => s && s.date && s.ndvi != null).slice().sort((a, b) => (a.date < b.date ? 1 : -1));
    const opticalAge = os.length ? daysBetween(os[0].date, todayISO) : null, radarAge = rs.length ? daysBetween(rs[0].date, todayISO) : null;
    return { opticalDate: os.length ? os[0].date : null, opticalAge, radarDate: rs.length ? rs[0].date : null, radarAge,
             opticalOld: opticalAge === null || opticalAge >= RADAR_BRIDGE_DAYS, radarNewer: rs.length > 0 && (os.length === 0 || rs[0].date > os[0].date) };
  }

  // ───────────────────────── multi-index model (NDVI + NDMI + NDRE) ─────────────────────────
  const sortedBy = (series, key) => (series || []).filter(s => s && s[key] != null).slice().sort((a, b) => (a.date < b.date ? -1 : 1));
  /** Latest value of an index and its change since the previous clear scene. dir: 'up' | 'down' | 'flat' (change smaller than `noise`). */
  function indexTrend(series, key, noise) {
    noise = noise == null ? 0.03 : noise;
    const v = sortedBy(series, key); if (!v.length) return null;
    const last = v[v.length - 1], prev = v.length > 1 ? v[v.length - 2] : null, d = prev ? last[key] - prev[key] : null;
    return { value: last[key], date: last.date, prev: prev ? prev[key] : null, delta: d, dir: d == null ? null : (d > noise ? 'up' : d < -noise ? 'down' : 'flat'), n: v.length };
  }
  /** NDMI anomaly: is the newest NDMI clearly below this field's OWN earlier trend? (needs the newest + at least 2 earlier clear scenes) */
  function ndmiAnomaly(series, thr) {
    thr = thr == null ? 0.06 : thr;
    const v = sortedBy(series, 'ndmi'); if (v.length < 3) return null;
    const now = v[v.length - 1].ndmi, older = v.slice(0, -1).map(s => s.ndmi), base = older.reduce((a, b) => a + b, 0) / older.length;
    return { now, base, drop: base - now, flag: base - now > thr, date: v[v.length - 1].date };
  }
  const NDVI_SATURATED = 0.75;   // above this the canopy is dense and NDVI stops separating healthy from stressed: NDRE takes over

  // ───────────────────────── soil estimate (SoilGrids + Saxton & Rawls 2006) ─────────────────────────
  const SG_LAYERS = [['0-5cm', 5], ['5-15cm', 15], ['15-30cm', 30], ['30-60cm', 60]];
  function saxtonRawls(S, C, OM) {
    const t1500t = -0.024 * S + 0.487 * C + 0.006 * OM + 0.005 * S * OM - 0.013 * C * OM + 0.068 * S * C + 0.031;
    const wp = t1500t + (0.14 * t1500t - 0.02);
    const t33t = -0.251 * S + 0.195 * C + 0.011 * OM + 0.006 * S * OM - 0.027 * C * OM + 0.452 * S * C + 0.299;
    const fc = t33t + (1.283 * t33t * t33t - 0.374 * t33t - 0.015);
    return { fc, wp };
  }
  function depthWeighted(byLabel, rootM) {
    const rootCm = rootM * 100; let top = 0, tot = 0, w = 0;
    for (const [label, bottom] of SG_LAYERS) {
      const v = byLabel[label], th = Math.max(0, Math.min(bottom, rootCm) - top);
      if (th > 0 && v !== null && v !== undefined && isFinite(v)) { tot += v * th; w += th; }   // SoilGrids returns null where it has no data (built-up, water): skip, never count as 0
      top = bottom;
    }
    return w > 0 ? tot / w : NaN;
  }
  function soilFromSoilGrids(doc, rootM) {
    const g = {};
    doc.properties.layers.forEach(l => { g[l.name] = {}; l.depths.forEach(d => { g[l.name][d.label] = d.values.mean; }); });
    const sand = depthWeighted(g.sand, rootM) / 1000, clay = depthWeighted(g.clay, rootM) / 1000;
    const om = Math.min(8, depthWeighted(g.soc, rootM) / 10 * 1.724 / 10);
    if (!isFinite(sand) || !isFinite(clay) || sand + clay < 0.05 || sand + clay > 1.0) throw new Error('SoilGrids has no soil data for this location');
    const { fc, wp } = saxtonRawls(sand, clay, isFinite(om) ? om : 1.5);
    if (!(fc > wp + 0.03) || fc > 0.55 || wp < 0.01 || fc - wp > 0.30) throw new Error('soil estimate outside the physical range for this location');   // reject nonsense instead of modelling it
    return { theta_fc: +fc.toFixed(3), theta_wp: +wp.toFixed(3), sand: +sand.toFixed(3), clay: +clay.toFixed(3), om_pct: +om.toFixed(2),
             source: 'ESTIMATE: SoilGrids 250 m + Saxton-Rawls 2006' };
  }
  async function fetchSoil(lat, lng, rootM, fetchFn) {
    const q = 'https://rest.isric.org/soilgrids/v2.0/properties/query?lon=' + lng + '&lat=' + lat +
      '&property=sand&property=clay&property=soc' + SG_LAYERS.map(l => '&depth=' + l[0]).join('') + '&value=mean';
    const r = await fetchFn(q); if (!r.ok) throw new Error('SoilGrids ' + r.status);
    return soilFromSoilGrids(await r.json(), rootM);
  }

  // ── backup soil source: OpenLandMap's copy of SoilGrids 250 m (v0.2, 2017). Global Cloud-Optimized GeoTIFFs on a public bucket (CORS open, range reads),
  //    read straight from the page. Used when the SoilGrids REST service is down or slow (it often is). Same kind of data, an older release, so it is
  //    flagged in `source` and retried against the main service after a week. Values: sand and clay in %, organic carbon in units of 5 g/kg, 255 = no data.
  const OLM_BASE = 'https://s3.eu-central-1.wasabisys.com/openlandmap/predicted250m/';
  const OLM_PROPS = { sand: 'sol_sand.wfraction_usda.3a1a1a', clay: 'sol_clay.wfraction_usda.3a1a1a', soc: 'sol_organic.carbon_usda.6a1c' };
  const OLM_LAYERS = [[0, 0, 5], [10, 5, 20], [30, 20, 45], [60, 45, 80], [100, 80, 125]];   // [depth of the file in cm, layer top, layer bottom]: each file stands for the layer around its depth
  const olmUrl = (prop, d) => OLM_BASE + OLM_PROPS[prop] + '_m_250m_b' + d + '..' + d + 'cm_1950..2017_v0.2.tif';
  const olmLayersFor = rootM => OLM_LAYERS.filter(l => l[1] < rootM * 100);
  /** vals = { sand: {0: 31, 10: 31, ...}, clay: {...}, soc: {...} } (null where there is no data) -> the same estimate object as soilFromSoilGrids. */
  function soilFromOlm(vals, rootM) {
    const rootCm = rootM * 100, mean = prop => {
      let tot = 0, w = 0;
      olmLayersFor(rootM).forEach(([d, top, bot]) => { const v = vals[prop] && vals[prop][d], th = Math.max(0, Math.min(bot, rootCm) - top);
        if (th > 0 && v !== null && v !== undefined && isFinite(v)) { tot += v * th; w += th; } });
      return w > 0 ? tot / w : NaN;
    };
    const sand = mean('sand') / 100, clay = mean('clay') / 100, soc = mean('soc') * 5, om = Math.min(8, soc * 1.724 / 10);
    if (!isFinite(sand) || !isFinite(clay) || sand + clay < 0.05 || sand + clay > 1.0) throw new Error('OpenLandMap has no soil data for this location');
    const { fc, wp } = saxtonRawls(sand, clay, isFinite(om) ? om : 1.5);
    if (!(fc > wp + 0.03) || fc > 0.55 || wp < 0.01 || fc - wp > 0.30) throw new Error('soil estimate outside the physical range for this location');
    return { theta_fc: +fc.toFixed(3), theta_wp: +wp.toFixed(3), sand: +sand.toFixed(3), clay: +clay.toFixed(3), om_pct: +(isFinite(om) ? om : 1.5).toFixed(2),
             source: 'ESTIMATE: SoilGrids 250 m (OpenLandMap copy, v0.2) + Saxton-Rawls 2006' };
  }
  async function fetchSoilOlm(lat, lng, rootM, GeoTIFF) {
    const jobs = [];
    Object.keys(OLM_PROPS).forEach(prop => olmLayersFor(rootM).forEach(([d]) => jobs.push((async () => {
      const img = await (await GeoTIFF.fromUrl(olmUrl(prop, d))).getImage();
      const [ox, oy] = img.getOrigin(), [rx, ry] = img.getResolution(), x = Math.floor((lng - ox) / rx), y = Math.floor((lat - oy) / ry);
      if (x < 0 || y < 0 || x >= img.getWidth() || y >= img.getHeight()) return [prop, d, null];
      const v = (await img.readRasters({ window: [x, y, x + 1, y + 1], samples: [0] }))[0][0];
      return [prop, d, (v === 255 || v > 100 || !isFinite(v)) ? null : v];
    })())));
    const vals = { sand: {}, clay: {}, soc: {} };
    (await Promise.all(jobs)).forEach(([prop, d, v]) => { vals[prop][d] = v; });
    return soilFromOlm(vals, rootM);
  }
  /** Soil estimate with a backup: ask the SoilGrids service; if it has not answered after 6 s (or fails), also read the OpenLandMap copy; the first good answer wins. */
  function fetchSoilAny(lat, lng, rootM, deps) {
    const d = deps || {}, wait = ms => new Promise(r => setTimeout(r, ms));
    const cap = (p, ms) => Promise.race([p, wait(ms).then(() => { throw new Error('soil timed out'); })]);
    const main = cap(fetchSoil(lat, lng, rootM, d.fetchFn), d.mainMs || 35000);
    const backup = !d.GeoTIFF ? Promise.reject(new Error('no backup')) : (async () => {
      const first = await Promise.race([wait(d.backupDelayMs == null ? 6000 : d.backupDelayMs).then(() => 'slow'), main.then(() => 'ok', () => 'fail')]);
      if (first === 'ok') return main;                                 // the main service answered in time: the backup is never touched
      return cap(fetchSoilOlm(lat, lng, rootM, d.GeoTIFF), d.backupMs || 40000);
    })();
    return Promise.any([main, backup]).catch(e => { throw (e && e.errors && e.errors[0]) || e; });
  }

  // ───────────────────────── FAO-56 model (same equations as scripts/agrisat_model.py) ─────────────────────────
  const tawMm = (fc, wp, zr) => 1000 * (fc - wp) * zr;
  function ks(dr, taw, p) { const raw = p * taw; return dr <= raw ? 1 : Math.max(0, (taw - dr) / ((1 - p) * taw)); }
  const effRain = (r, min = 5, f = 0.8) => (r < min ? 0 : f * r);
  function step(drPrev, et0, kc, rain, irrig, taw, p) {
    const k = ks(drPrev, taw, p), etc = et0 * kc * k;
    return { dr: Math.min(Math.max(drPrev + etc - effRain(rain) - irrig, 0), taw), etc, ks: k };
  }
  // ───────────────────────── uncertainty ensemble (same idea as scripts/uncertainty.py) ─────────────────────────
  // 200 copies of the water balance, each with a slightly different but plausible soil / crop / weather error. The spread of the
  // copies gives a probability, a range and a confidence level instead of one falsely precise number. Deterministic (seeded).
  const UNC_N = 200;
  const UNC_SD_EST = { fc: 0.04, wp: 0.03, zr: 0.20, p: 0.08, kc: 0.10, et0: 0.08, rain: 0.15 };
  const UNC_SD_MEAS = { fc: 0.01, wp: 0.008, zr: 0.08, p: 0.04, kc: 0.05, et0: 0.08, rain: 0.15 };
  function mulberry32(a) { return function () { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
  function gaussOf(rng) { return function () { let u = 0; while (!u) u = rng(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * rng()); }; }
  const clampN = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  function uncParams(soil, crop, soilMeasured, cropConfirmed) {
    const sd = Object.assign({}, UNC_SD_EST);
    if (soilMeasured) Object.assign(sd, { fc: UNC_SD_MEAS.fc, wp: UNC_SD_MEAS.wp, zr: UNC_SD_MEAS.zr });
    if (cropConfirmed) Object.assign(sd, { p: UNC_SD_MEAS.p, kc: UNC_SD_MEAS.kc });
    const out = [];
    for (let i = 0; i < UNC_N; i++) {
      const g = gaussOf(mulberry32(1000003 * (i + 1)));
      const fc = clampN(soil.theta_fc + g() * sd.fc, 0.10, 0.55);
      const wp = clampN(soil.theta_wp + g() * sd.wp, 0.03, fc - 0.04);
      const zr = clampN(crop.root_depth_m * Math.max(0.2, 1 + g() * sd.zr), 0.15, 1.5);
      const p = clampN(crop.p + g() * sd.p, 0.20, 0.70);
      out.push({ taw: tawMm(fc, wp, zr), p, kc: Math.max(0.5, 1 + g() * sd.kc), et0: Math.max(0.5, 1 + g() * sd.et0), rain: Math.max(0.3, 1 + g() * sd.rain) });
    }
    return out;
  }
  function uncInit(soil, crop, startMm, initSd, soilMeasured, cropConfirmed) {
    return uncParams(soil, crop, soilMeasured, cropConfirmed).map((pr, i) => {
      const g0 = gaussOf(mulberry32(7919 * (i + 3)));
      return Object.assign({}, pr, { dr: clampN(startMm + g0() * initSd * pr.taw, 0, pr.taw) });
    });
  }
  function uncStep(members, et0, kc, rain, farmerRain, irrig) {
    for (const m of members) m.dr = step(m.dr, et0 * m.et0, Math.min(kc * m.kc, 1.3), farmerRain ? rain : rain * m.rain, irrig, m.taw, m.p).dr;
  }
  function pctile(sorted, q) { if (!sorted.length) return null; const pos = (sorted.length - 1) * q, lo = Math.floor(pos), hi = Math.min(lo + 1, sorted.length - 1); return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo); }
  function confidenceLevel(p) { const a = Math.max(p, 1 - p); return a >= 0.90 ? 'HIGH' : a >= 0.75 ? 'MEDIUM' : 'LOW'; }
  function wpct(vals, w, q) {                           // weighted quantile (same step rule as scripts/uncertainty.py)
    const pairs = vals.map((v, i) => [v, w[i]]).sort((a, b) => a[0] - b[0]), tot = w.reduce((s, x) => s + x, 0);
    if (!pairs.length || tot <= 0) return null;
    let cum = 0; for (const [v, x] of pairs) { cum += x; if (cum >= q * tot - 1e-12) return v; }
    return pairs[pairs.length - 1][0];
  }
  function uncSummary(members, fwd, eff, areaM2, flowLph, weights) {
    if (weights) {
      const wsum = weights.reduce((s, x) => s + x, 0), need = members.map(m => !(fwd > 10) && m.dr >= m.p * m.taw);
      const p = members.reduce((s, m, i) => s + (need[i] ? weights[i] : 0), 0) / wsum;
      const dr = members.map(m => m.dr), nw = weights.filter((x, i) => need[i]);
      const lit = areaM2 ? members.filter((m, i) => need[i]).map(m => m.dr / eff * areaM2) : [];
      const q = (vals, w) => vals.length ? { p10: wpct(vals, w, 0.1), p50: wpct(vals, w, 0.5), p90: wpct(vals, w, 0.9) } : null;
      return { n: members.length, pIrrigate: p, confidence: confidenceLevel(p), drMm: q(dr, weights), litres: q(lit, nw),
               hours: flowLph && lit.length ? q(lit.map(l => l / flowLph), nw) : null, weighted: true };
    }
    const need = members.filter(m => !(fwd > 10) && m.dr >= m.p * m.taw);
    const p = need.length / members.length;
    const dr = members.map(m => m.dr).sort((a, b) => a - b);
    const lit = areaM2 ? need.map(m => m.dr / eff * areaM2).sort((a, b) => a - b) : [];
    const hrs = flowLph && lit.length ? lit.map(l => l / flowLph) : [];
    const q = (arr) => arr.length ? { p10: pctile(arr, 0.1), p50: pctile(arr, 0.5), p90: pctile(arr, 0.9) } : null;
    return { n: members.length, pIrrigate: p, confidence: confidenceLevel(p), drMm: q(dr), litres: q(lit), hours: q(hrs) };
  }


  // ───────────────────────── satellite self-correction (port of scripts/assimilate.py) ─────────────────────────
  // Members whose wet/dry history follows the Sentinel-1 radar get more weight. Both series are standardised, so the unknown
  // radar-to-moisture relation cancels. The correction is ACTIVE only after it passed a test on radar passes it had not seen;
  // before that it only reports ("shadow"). Not the same random numbers as the Python job, so figures are close, not identical.
  const ASM = { SPINUP: 30, MIN_SCENES: 8, SIGMA: 0.6, MIN_ESS: 20, TIE_DB: 0.7, TIE_SAT: 0.03, MIN_TESTS: 5, MIN_HIT: 0.70 };
  const radarIndex = r => (r.vvDb + r.vhDb) / 2;
  function zscores(xs) {
    const n = xs.length, m = xs.reduce((s, x) => s + x, 0) / n, sd = Math.sqrt(xs.reduce((s, x) => s + (x - m) * (x - m), 0) / n);
    return sd > 1e-9 ? xs.map(x => (x - m) / sd) : null;
  }
  /** forcing: [{date, et0, kc, rain, irr}]. anchor: {date, mm, sd} (a state the owner told us). Returns {traj: [Map date->saturation], finalDr}. */
  function replayEnsemble(forcing, params, initFrac, initSd, anchor) {
    const dr = params.map((pr, i) => clampN((1 - initFrac) * pr.taw + gaussOf(mulberry32(913 * (i + 1) + 7))() * initSd * pr.taw, 0, pr.taw));
    const traj = params.map(() => new Map());
    for (const f of forcing) {
      if (anchor && f.date === anchor.date) params.forEach((pr, i) => { dr[i] = clampN(anchor.mm + gaussOf(mulberry32(4711 * (i + 1)))() * anchor.sd * pr.taw, 0, pr.taw); });
      params.forEach((pr, i) => { dr[i] = step(dr[i], f.et0 * pr.et0, Math.min(f.kc * pr.kc, 1.3), f.rain * pr.rain, f.irr, pr.taw, pr.p).dr; traj[i].set(f.date, 1 - dr[i] / pr.taw); });
    }
    return { traj, finalDr: dr.slice() };
  }
  const essOf = w => 1 / w.reduce((s, x) => s + x * x, 0);
  function likelihoodWeights(satAtObs, zObs, minEss) {
    const d = satAtObs.map(s => { const z = zscores(s); return z ? Math.sqrt(z.reduce((a, x, k) => a + (x - zObs[k]) * (x - zObs[k]), 0) / zObs.length) : 1; });
    const kEff = Math.max(1, zObs.length / 2); let s = ASM.SIGMA;
    for (let it = 0; it < 40; it++) {
      let w = d.map(x => Math.exp(-0.5 * kEff * (x / s) * (x / s))); const tot = w.reduce((a, x) => a + x, 0);
      if (tot <= 0) { s *= 1.5; continue; }
      w = w.map(x => x / tot); if (essOf(w) >= minEss) return { w, sigma: s };
      s *= 1.25;
    }
    return { w: d.map(() => 1 / d.length), sigma: s };
  }
  const trustFloor = (rPrior, n) => n * (0.9 - 0.8 * Math.min(1, Math.max(0, (rPrior - 0.3) / 0.4)));
  const meanCorr = (a, b) => { const za = zscores(a); return za ? za.reduce((s, x, k) => s + x * b[k], 0) / b.length : 0; };
  const wmeanOf = (v, w) => v.reduce((s, x, i) => s + x * w[i], 0);
  const wsdOf = (v, w) => { const m = wmeanOf(v, w); return Math.sqrt(v.reduce((s, x, i) => s + w[i] * (x - m) * (x - m), 0)); };
  function rollingValidation(sat, obsDb) {
    let hp = 0, hq = 0, tests = 0; const N = sat.length;
    for (let k = ASM.MIN_SCENES; k < obsDb.length; k++) {
      const zo = zscores(obsDb.slice(0, k)); if (!zo) continue;
      const pm = Array.from({ length: k }, (_, j) => sat.reduce((s, m) => s + m[j], 0) / N);
      const { w } = likelihoodWeights(sat.map(m => m.slice(0, k)), zo, Math.max(ASM.MIN_ESS, trustFloor(meanCorr(pm, zo), N)));
      const postPrev = wmeanOf(sat.map(m => m[k - 1]), w), postNow = wmeanOf(sat.map(m => m[k]), w);
      const priPrev = sat.reduce((s, m) => s + m[k - 1], 0) / N, priNow = sat.reduce((s, m) => s + m[k], 0) / N, dO = obsDb[k] - obsDb[k - 1];
      if (Math.abs(dO) < ASM.TIE_DB || Math.abs(postNow - postPrev) < ASM.TIE_SAT || Math.abs(priNow - priPrev) < ASM.TIE_SAT) continue;
      tests++; hp += (dO > 0) === (postNow > postPrev) ? 1 : 0; hq += (dO > 0) === (priNow > priPrev) ? 1 : 0;
    }
    return { tests, hitsPosterior: hp, hitsPrior: hq };
  }
  /** radar: [{date, vvDb, vhDb}]. mode: 'auto' | 'shadow' | 'off'. */
  function assimilateRadar(forcing, params, radar, mode, anchor) {
    if (mode === 'off' || !forcing.length) return { status: 'off', weights: null, finalDr: null, report: { status: 'off' } };
    const { traj, finalDr } = replayEnsemble(forcing, params, 0.5, 0.25, anchor);
    const first = addDays(forcing[0].date, ASM.SPINUP), last = forcing[forcing.length - 1].date;
    const obs = radar.filter(r => r.date >= forcing[0].date && r.date <= last && isFinite(r.vvDb) && isFinite(r.vhDb)).sort((a, b) => (a.date < b.date ? -1 : 1));
    const scored = obs.filter(r => r.date >= first), report = { scenesInWindow: obs.length, scenesScored: scored.length };
    if (scored.length < ASM.MIN_SCENES) return { status: 'collecting', weights: null, finalDr, report: Object.assign(report, { status: 'collecting', needs: ASM.MIN_SCENES }) };
    const obsDb = scored.map(radarIndex), zObs = zscores(obsDb);
    if (!zObs) return { status: 'collecting', weights: null, finalDr, report: Object.assign(report, { status: 'collecting', flat: true }) };
    const sat = traj.map(m => scored.map(r => m.get(r.date))), N = params.length;
    const priorMean = zObs.map((_, k) => sat.reduce((s, m) => s + m[k], 0) / N), rPrior = meanCorr(priorMean, zObs);
    const trust = Math.min(1, Math.max(0, (rPrior - 0.3) / 0.4));
    const { w, sigma } = likelihoodWeights(sat, zObs, Math.max(ASM.MIN_ESS, trustFloor(rPrior, N)));
    const postMean = zObs.map((_, k) => wmeanOf(sat.map(m => m[k]), w)), val = rollingValidation(sat, obsDb);
    const hit = val.tests ? val.hitsPosterior / val.tests : null;
    const validated = val.tests >= ASM.MIN_TESTS && hit >= ASM.MIN_HIT && val.hitsPosterior >= val.hitsPrior;
    const status = validated && mode === 'auto' ? 'active' : 'shadow', taw = params.map(p => p.taw), uni = taw.map(() => 1 / N);
    Object.assign(report, { status, validated, validation: val, hitRate: hit, ess: essOf(w), members: N, sigma, trust,
      correlationPrior: rPrior, correlationPosterior: meanCorr(postMean, zObs), lastScene: scored[scored.length - 1].date,
      tawMm: { prior: [wmeanOf(taw, uni), wsdOf(taw, uni)], posterior: [wmeanOf(taw, w), wsdOf(taw, w)] } });
    return { status, weights: w, finalDr, report };
  }

  const canopy = (n, s, f) => Math.min(1, Math.max(0, (n - s) / (f - s)));
  const kcFromNdvi = (n, c) => c.kcb_min + (c.kcb_max - c.kcb_min) * canopy(n, c.ndvi_soil, c.ndvi_full);
  function interpNdvi(series, day) {        // series: [{date:'YYYY-MM-DD', ndvi}] ; returns {ndvi, age}
    const d = new Date(day + 'T00:00:00Z').getTime(), pts = series.filter(s => s.ndvi != null).map(s => ({ t: new Date(s.date + 'T00:00:00Z').getTime(), v: s.ndvi })).sort((a, b) => a.t - b.t);
    const past = pts.filter(p => p.t <= d); if (!past.length) return { ndvi: null, age: null };
    const last = past[past.length - 1], next = pts.find(p => p.t > d), age = Math.round((d - last.t) / 864e5);
    if (next && next.t > last.t) return { ndvi: last.v + (next.v - last.v) * (d - last.t) / (next.t - last.t), age };
    return { ndvi: last.v, age };
  }
  // Typical FAO-56 (Allen et al. 1998) basal coefficients, depletion fraction p, a representative effective root depth for
  // irrigation scheduling, and stage lengths in days [initial, development, mid, late]. TYPICAL values only — the farm's
  // variety, climate and growth stage change them; confirm locally (faculty / extension officer).
  const CROPS = {
    general:    { cat: 'other', kcb_ini: 0.30, kcb_mid: 1.15, kcb_end: 0.60, p: 0.50, zr: 0.40, stages: null },
    rice: { cat: 'cereals', kcb_ini: 1.00, kcb_mid: 1.15, kcb_end: 0.60, p: 0.20, zr: 0.50, stages: [30, 30, 60, 30] },
    wheat: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.20, p: 0.55, zr: 1.00, stages: [20, 30, 60, 30] },
    maize: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 1.15, kcb_end: 0.25, p: 0.55, zr: 0.90, stages: [20, 35, 40, 30] },
    sorghum: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.35, p: 0.55, zr: 1.00, stages: [20, 35, 40, 30] },
    bajra: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.25, p: 0.55, zr: 1.00, stages: [15, 25, 40, 25] },
    ragi: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.25, p: 0.55, zr: 0.80, stages: [20, 30, 40, 30] },
    barley: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.15, p: 0.55, zr: 1.00, stages: [15, 25, 50, 30] },
    smallmillets: { cat: 'cereals', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.25, p: 0.55, zr: 0.80, stages: [15, 25, 35, 25] },
    chickpea: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.25, p: 0.50, zr: 0.80, stages: [20, 30, 40, 20] },
    tur: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.45, p: 0.50, zr: 1.00, stages: [30, 60, 60, 30] },
    mung: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.30, p: 0.50, zr: 0.60, stages: [15, 20, 25, 15] },
    urad: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.30, p: 0.50, zr: 0.60, stages: [15, 20, 25, 15] },
    lentil: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.20, p: 0.50, zr: 0.60, stages: [20, 30, 50, 30] },
    matar: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.30, p: 0.35, zr: 0.60, stages: [20, 30, 35, 15] },
    cowpea: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.30, p: 0.45, zr: 0.70, stages: [20, 30, 30, 20] },
    horsegram: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.30, p: 0.50, zr: 0.60, stages: [20, 30, 30, 20] },
    soybean: { cat: 'pulses', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.30, p: 0.50, zr: 0.60, stages: [20, 30, 45, 25] },
    groundnut: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.55, p: 0.50, zr: 0.50, stages: [25, 35, 45, 25] },
    mustard: { cat: 'oilseeds', kcb_ini: 0.20, kcb_mid: 1.05, kcb_end: 0.25, p: 0.60, zr: 1.00, stages: [20, 30, 50, 25] },
    sunflower: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.25, p: 0.45, zr: 1.00, stages: [25, 35, 45, 25] },
    sesame: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.25, p: 0.60, zr: 0.90, stages: [20, 30, 40, 20] },
    safflower: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.20, p: 0.60, zr: 1.20, stages: [25, 35, 55, 30] },
    castor: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.40, p: 0.50, zr: 1.00, stages: [25, 40, 65, 50] },
    linseed: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.20, p: 0.50, zr: 0.90, stages: [25, 35, 50, 25] },
    niger: { cat: 'oilseeds', kcb_ini: 0.15, kcb_mid: 0.90, kcb_end: 0.25, p: 0.50, zr: 0.60, stages: [20, 30, 35, 20] },
    cotton: { cat: 'cash', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.50, p: 0.65, zr: 1.00, stages: [30, 50, 60, 55] },
    sugarcane: { cat: 'cash', kcb_ini: 0.15, kcb_mid: 1.20, kcb_end: 0.50, p: 0.65, zr: 1.20, stages: [50, 70, 220, 140] },
    jute: { cat: 'cash', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.55, p: 0.50, zr: 0.80, stages: [20, 30, 45, 15] },
    tobacco: { cat: 'cash', kcb_ini: 0.15, kcb_mid: 1.05, kcb_end: 0.70, p: 0.50, zr: 0.80, stages: [20, 30, 50, 25] },
    tomato: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.60, p: 0.40, zr: 0.60, stages: [30, 40, 40, 25] },
    brinjal: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.70, p: 0.45, zr: 0.70, stages: [30, 40, 40, 20] },
    chilli: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.70, p: 0.30, zr: 0.60, stages: [25, 35, 40, 20] },
    okra: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.70, p: 0.45, zr: 0.60, stages: [20, 30, 40, 20] },
    potato: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.60, p: 0.35, zr: 0.50, stages: [25, 30, 45, 30] },
    onion: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.70, p: 0.30, zr: 0.40, stages: [20, 35, 60, 30] },
    garlic: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.50, p: 0.30, zr: 0.40, stages: [20, 30, 60, 30] },
    cabbage: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.85, p: 0.45, zr: 0.50, stages: [25, 30, 35, 15] },
    cauliflower: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.85, p: 0.45, zr: 0.50, stages: [25, 30, 30, 10] },
    cucumber: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.70, p: 0.50, zr: 0.70, stages: [20, 30, 40, 15] },
    gourds: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.70, p: 0.50, zr: 0.70, stages: [20, 30, 40, 15] },
    pumpkin: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.65, p: 0.35, zr: 1.00, stages: [20, 30, 30, 20] },
    watermelon: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.70, p: 0.40, zr: 0.80, stages: [20, 30, 30, 30] },
    muskmelon: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.65, p: 0.40, zr: 0.80, stages: [25, 35, 40, 20] },
    carrot: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.75, p: 0.35, zr: 0.50, stages: [20, 30, 50, 20] },
    radish: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.85, kcb_end: 0.75, p: 0.30, zr: 0.40, stages: [10, 15, 15, 5] },
    leafy: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.90, p: 0.20, zr: 0.30, stages: [20, 20, 15, 5] },
    sweetpotato: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.55, p: 0.65, zr: 1.00, stages: [20, 30, 60, 40] },
    cassava: { cat: 'veg', kcb_ini: 0.20, kcb_mid: 0.80, kcb_end: 0.40, p: 0.35, zr: 1.00, stages: [20, 40, 90, 90] },
    vegetables: { cat: 'veg', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.80, p: 0.40, zr: 0.40, stages: [25, 30, 30, 15] },
    ginger: { cat: 'spices', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.80, p: 0.30, zr: 0.40, stages: [30, 40, 60, 30] },
    turmeric: { cat: 'spices', kcb_ini: 0.15, kcb_mid: 1.00, kcb_end: 0.75, p: 0.30, zr: 0.50, stages: [40, 60, 100, 60] },
    coriander: { cat: 'spices', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.80, p: 0.40, zr: 0.50, stages: [20, 25, 25, 10] },
    cumin: { cat: 'spices', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.25, p: 0.40, zr: 0.60, stages: [20, 30, 40, 20] },
    fennel: { cat: 'spices', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.40, p: 0.40, zr: 0.60, stages: [20, 30, 45, 25] },
    fenugreek: { cat: 'spices', kcb_ini: 0.15, kcb_mid: 0.95, kcb_end: 0.80, p: 0.40, zr: 0.50, stages: [15, 20, 25, 10] },
    banana: { cat: 'fruit', kcb_ini: 0.15, kcb_mid: 1.10, kcb_end: 0.90, p: 0.35, zr: 0.70, stages: [120, 90, 120, 60] },
    mango: { cat: 'fruit', kcb_ini: 0.50, kcb_mid: 0.80, kcb_end: 0.70, p: 0.50, zr: 1.50, stages: null },
    papaya: { cat: 'fruit', kcb_ini: 0.55, kcb_mid: 1.00, kcb_end: 0.90, p: 0.40, zr: 1.00, stages: null },
    guava: { cat: 'fruit', kcb_ini: 0.45, kcb_mid: 0.80, kcb_end: 0.70, p: 0.50, zr: 1.20, stages: null },
    citrus: { cat: 'fruit', kcb_ini: 0.55, kcb_mid: 0.65, kcb_end: 0.60, p: 0.50, zr: 1.20, stages: null },
    pomegranate: { cat: 'fruit', kcb_ini: 0.35, kcb_mid: 0.75, kcb_end: 0.60, p: 0.50, zr: 1.00, stages: null },
    grapes: { cat: 'fruit', kcb_ini: 0.15, kcb_mid: 0.70, kcb_end: 0.35, p: 0.45, zr: 1.00, stages: [25, 40, 70, 50] },
    sapota: { cat: 'fruit', kcb_ini: 0.55, kcb_mid: 0.75, kcb_end: 0.70, p: 0.50, zr: 1.50, stages: null },
    coconut: { cat: 'fruit', kcb_ini: 0.60, kcb_mid: 0.85, kcb_end: 0.80, p: 0.45, zr: 1.50, stages: null },
    cashew: { cat: 'fruit', kcb_ini: 0.45, kcb_mid: 0.65, kcb_end: 0.60, p: 0.50, zr: 1.50, stages: null },
    apple: { cat: 'fruit', kcb_ini: 0.40, kcb_mid: 0.95, kcb_end: 0.70, p: 0.50, zr: 1.00, stages: null },
    tea: { cat: 'fruit', kcb_ini: 0.75, kcb_mid: 0.95, kcb_end: 0.90, p: 0.40, zr: 0.90, stages: null },
    coffee: { cat: 'fruit', kcb_ini: 0.75, kcb_mid: 0.95, kcb_end: 0.90, p: 0.40, zr: 1.00, stages: null },
    arecanut: { cat: 'fruit', kcb_ini: 0.60, kcb_mid: 0.90, kcb_end: 0.80, p: 0.40, zr: 1.00, stages: null },
    berseem: { cat: 'fodder', kcb_ini: 0.30, kcb_mid: 1.05, kcb_end: 0.95, p: 0.50, zr: 0.80, stages: null },
    lucerne: { cat: 'fodder', kcb_ini: 0.30, kcb_mid: 1.15, kcb_end: 1.05, p: 0.55, zr: 1.50, stages: null },
    napier: { cat: 'fodder', kcb_ini: 0.40, kcb_mid: 1.00, kcb_end: 0.90, p: 0.60, zr: 1.00, stages: null }
  };
  const CROP_CATS = ['cereals', 'pulses', 'oilseeds', 'cash', 'veg', 'spices', 'fruit', 'fodder', 'other'];  function stageKc(dap, curve) {                       // linear interpolation over [[dap, kc], ...]
    if (dap <= curve[0][0]) return curve[0][1];
    for (let i = 1; i < curve.length; i++) if (dap <= curve[i][0]) { const a = curve[i - 1], b = curve[i]; return a[1] + (b[1] - a[1]) * (dap - a[0]) / (b[0] - a[0]); }
    return curve[curve.length - 1][1];
  }
  /** Crop object for advise(): NDVI->Kc limits from the crop's Kcb, p, root depth, and a days-after-planting stage curve. */
  function cropParams(id, plantingDate) {
    const c = CROPS[id] || CROPS.general, o = Object.assign({}, DEFAULT_CROP, { kcb_min: c.kcb_ini, kcb_max: c.kcb_mid, p: c.p, root_depth_m: c.zr });
    o.kc_fallback = (c.kcb_ini + c.kcb_mid) / 2;
    if (c.stages && plantingDate) {
      const [a, b, m, l] = c.stages;
      o.planting_date = plantingDate;
      o.stage_curve = [[0, c.kcb_ini], [a, c.kcb_ini], [a + b, c.kcb_mid], [a + b + m, c.kcb_mid], [a + b + m + l, c.kcb_end]];
    }
    return o;
  }
  /** Pump size -> litres per hour. unit: 'lph' | 'lpm' | 'm3h' | 'hp'. HP is only an ESTIMATE: delivered water = efficiency x power / (rho g head). */
  const PUMP_UNIT_LPH = { lph: 1, lpm: 60, m3h: 1000 };
  function pumpFlowLph(value, unit, headM) {
    const v = parseFloat(value); if (!(v > 0)) return null;
    let q;
    if (unit === 'hp') { const H = headM > 0 ? +headM : 20; q = 0.40 * v * 745.7 / (1000 * 9.81 * H) * 3.6e6; }   // eta 0.40 (small farm pumps), W -> m3/s -> L/h
    else q = v * (PUMP_UNIT_LPH[unit] || 1);
    q = Math.round(q / 10) * 10;
    return q >= 50 && q <= 2e6 ? q : null;
  }
  /** Hours the pump needs to put `mm` of water on `areaM2` (1 mm on 1 m2 = 1 litre), at `eff` application efficiency. */
  const pumpHoursFor = (mm, areaM2, flowLph, eff) => (flowLph > 0 && areaM2 > 0) ? mm * areaM2 / (eff || 0.88) / flowLph : null;
  const DEFAULT_CROP = { kcb_min: 0.30, kcb_max: 1.15, p: 0.5, ndvi_soil: 0.15, ndvi_full: 0.85, root_depth_m: 0.4, kc_fallback: 0.60, stale_days: 20 };
  const addDays = (iso, n) => new Date(new Date(iso + 'T00:00:00Z').getTime() + n * 864e5).toISOString().slice(0, 10);

  function kcForDay(day, ndvi, crop) {                  // same Kc rule as the daily loop in advise()
    const nd = interpNdvi(ndvi || [], day), stale = nd.ndvi === null || nd.age > crop.stale_days;
    if (!stale) return kcFromNdvi(nd.ndvi, crop);
    if (crop.stage_curve && crop.planting_date) return stageKc(Math.max(0, Math.round((new Date(day) - new Date(crop.planting_date)) / 864e5)), crop.stage_curve);
    return crop.kc_fallback;
  }
  /** Pure advice for one farm. weather: {time:[], rain:[], et0:[]} (past + forecast); events: [{date,type,value}]; today: 'YYYY-MM-DD' */
  function advise(a) {
    const crop = Object.assign({}, DEFAULT_CROP, a.crop || {});
    const soil = a.soil || { theta_fc: 0.28, theta_wp: 0.13, source: 'textbook estimate' };
    const taw = tawMm(soil.theta_fc, soil.theta_wp, crop.root_depth_m), p = crop.p, raw = p * taw;
    const idx = {}; a.weather.time.forEach((t, i) => { idx[t] = i; });
    const start = a.start && a.start.date >= a.weather.time[0] ? a.start : { date: a.weather.time[0], depletion_mm: 0, assumed: true };
    // Starting depletion: fracRaw = multiple of RAW (farmer's soil check: wet .1, moist .5, dry 1.2), frac = share of TAW, else mm
    const startMm = start.fracRaw != null ? start.fracRaw * raw : start.frac != null ? start.frac * taw : (start.depletion_mm || 0);
    const initSd = start.assumed ? 0.15 : (start.fracRaw != null || start.frac != null ? 0.08 : 0.10);
    const ens = uncInit(soil, crop, startMm, initSd, !!a.soilMeasured, !!a.cropConfirmed);
    let dr = Math.min(taw, startMm), lastKc = null, stale = false, lastNdvi = null, age = null, rows = [];
    const evSum = (day, type) => (a.events || []).filter(e => e.date === day && e.type === type).reduce((s, e) => s + e.value, 0);
    const yesterday = addDays(a.today, -1);
    for (let day = start.date; day <= yesterday; day = addDays(day, 1)) {
      const i = idx[day]; if (i === undefined) continue;
      const nd = interpNdvi(a.ndvi || [], day);
      stale = nd.ndvi === null || nd.age > crop.stale_days;
      let kc;
      if (!stale) kc = kcFromNdvi(nd.ndvi, crop);
      else if (crop.stage_curve && crop.planting_date) kc = stageKc(Math.max(0, Math.round((new Date(day) - new Date(crop.planting_date)) / 864e5)), crop.stage_curve);   // NDVI too old: crop-stage curve
      else kc = crop.kc_fallback;
      let rain = a.weather.rain[i] || 0; const farmerRain = evSum(day, 'rain_mm'); if (farmerRain > 0) rain = farmerRain;   // local report beats the grid
      const irrig = evSum(day, 'irrigation_mm');
      const r = step(dr, a.weather.et0[i] || 0, kc, rain, irrig, taw, p); dr = r.dr;
      uncStep(ens, a.weather.et0[i] || 0, kc, rain, farmerRain > 0, irrig);
      lastKc = kc; lastNdvi = nd.ndvi; age = nd.age; rows.push({ date: day, dr, rain, et0: a.weather.et0[i] });
    }
    if (lastKc == null) {                               // nothing balanced yet (start is today): still report today's Kc / NDVI
      const nd = interpNdvi(a.ndvi || [], yesterday); stale = nd.ndvi === null || nd.age > crop.stale_days; lastNdvi = nd.ndvi; age = nd.age;
      lastKc = !stale ? kcFromNdvi(nd.ndvi, crop) : (crop.stage_curve && crop.planting_date ? stageKc(Math.max(0, Math.round((new Date(yesterday) - new Date(crop.planting_date)) / 864e5)), crop.stage_curve) : crop.kc_fallback);
    }
    const fwd = [0, 1].reduce((s, k) => { const i = idx[addDays(a.today, k)]; return s + (i === undefined ? 0 : (a.weather.rain[i] || 0)); }, 0);
    let decision, reason;
    let reasonKey, rp;
    if (fwd > 10) { decision = 'WAIT_RAIN'; reasonKey = 'rWait'; rp = { mm: fwd.toFixed(0) }; reason = 'About ' + fwd.toFixed(0) + ' mm of rain is forecast in the next 2 days.'; }
    else if (dr >= raw) { decision = 'IRRIGATE'; reasonKey = 'rIrrigate'; rp = { dr: dr.toFixed(0), raw: raw.toFixed(0) }; reason = 'The root zone has lost ' + dr.toFixed(0) + ' mm; plants start to struggle at ' + raw.toFixed(0) + ' mm.'; }
    else { decision = 'OK'; reasonKey = 'rOk'; rp = { dr: dr.toFixed(0), raw: raw.toFixed(0) }; reason = 'Soil water is fine (' + dr.toFixed(0) + ' mm used of ' + raw.toFixed(0) + ' mm comfortable limit).'; }
    // ── satellite self-correction (only when the caller supplied a long radar history; see assimilateRadar) ──
    let radarCheck = null, weightedUnc = null;
    const effR = a.efficiency || 0.88;
    if (a.deep && a.deep.radar && a.deep.radar.length && a.deep.weather) {
      const wmap = {}; a.deep.weather.time.forEach((d, k) => { wmap[d] = { rain: a.deep.weather.rain[k] || 0, et0: a.deep.weather.et0[k] || 0 }; });
      a.weather.time.forEach((d, k) => { wmap[d] = { rain: a.weather.rain[k] || 0, et0: a.weather.et0[k] || 0 }; });
      const winDays = a.deep.windowDays || 300, forcing = [];
      for (let day = addDays(yesterday, -winDays); day <= yesterday; day = addDays(day, 1)) {
        const w = wmap[day]; if (!w) { forcing.length = 0; continue; }          // a gap in the weather: only the part after it is used
        const fr = evSum(day, 'rain_mm');
        forcing.push({ date: day, et0: w.et0, kc: kcForDay(day, a.ndvi, crop), rain: fr > 0 ? fr : w.rain, irr: evSum(day, 'irrigation_mm') });
      }
      const anchor = !start.assumed && forcing.length && start.date >= forcing[0].date && start.date <= yesterday ? { date: start.date, mm: Math.min(taw, startMm), sd: 0.04 } : null;
      if (forcing.length >= ASM.SPINUP + 30) {
        const params = uncParams(soil, crop, !!a.soilMeasured, !!a.cropConfirmed);
        radarCheck = assimilateRadar(forcing, params, a.deep.radar, a.deep.mode || 'auto', anchor);
        if (radarCheck.weights) {
          const members = params.map((pr, i) => Object.assign({}, pr, { dr: radarCheck.finalDr[i] }));
          weightedUnc = uncSummary(members, fwd, effR, a.areaM2 || 0, a.flowLph, radarCheck.weights);
          if (radarCheck.status === 'active') {
            const would = fwd > 10 ? 'WAIT_RAIN' : (weightedUnc.pIrrigate >= 0.5 ? 'IRRIGATE' : 'OK');
            if (decision !== 'WAIT_RAIN' && would !== decision) {
              decision = would; reasonKey = would === 'IRRIGATE' ? 'rRadarYes' : 'rRadarNo';
              rp = { pct: String(Math.round(100 * (would === 'IRRIGATE' ? weightedUnc.pIrrigate : 1 - weightedUnc.pIrrigate))) };
              reason = 'The radar-checked model says ' + (would === 'IRRIGATE' ? 'water is needed.' : 'no water is needed.');
              radarCheck.report.changed = true;
            }
            dr = Math.min(taw, weightedUnc.drMm.p50);                               // soil-water figure from the radar-matched runs
          } else {
            const would = fwd > 10 ? 'WAIT_RAIN' : (weightedUnc.pIrrigate >= 0.5 ? 'IRRIGATE' : 'OK');
            radarCheck.report.shadow = { pIrrigate: weightedUnc.pIrrigate, wouldDecide: would };
          }
        }
      } else radarCheck = { status: 'collecting', report: { status: 'collecting', shortHistory: true, days: forcing.length } };
    }
    const eff = a.efficiency || 0.88, grossMm = decision === 'IRRIGATE' ? dr / eff : 0, areaM2 = a.areaM2 || 0;
    const litres = grossMm * areaM2;
    const hours = a.flowLph && litres ? litres / a.flowLph : null;
    // days until the comfortable limit is reached at today's use
    const useMm = Math.max(0.1, (lastKc == null ? crop.kc_fallback : lastKc) * (a.weather.et0[idx[a.today]] || a.weather.et0[idx[yesterday]] || 4));
    const daysLeft = decision === 'OK' ? Math.max(0, (raw - dr) / useMm) : 0;
    const uncertainty = radarCheck && radarCheck.status === 'active' && weightedUnc ? weightedUnc : uncSummary(ens, fwd, eff, areaM2, a.flowLph);
    return { radar: radarCheck ? radarCheck.report : null, uncertainty, decision, reason, reasonKey, rp, dr, taw, raw, pct: 100 * dr / taw, grossMm, litres, hours, daysLeft, kc: lastKc, ndvi: lastNdvi, ndviAge: age, ndviStale: stale,
             forecastRain2d: fwd, soil, startAssumed: !!start.assumed, needsSetup: !!start.assumed, rows };
  }

  return { centroid, bbox, polygonAreaM2, squareFromArea, pointInPolygon, distToEdges, utmZone, toUTM, farmPixels,
           fromUTM, searchScenes, sceneNdvi, ndviSeries, saxtonRawls, depthWeighted, soilFromSoilGrids, fetchSoil, soilFromOlm, fetchSoilOlm, fetchSoilAny, olmLayersFor,
           tawMm, ks, effRain, step, kcFromNdvi, interpNdvi, advise, addDays, DEFAULT_CROP, CROPS, CROP_CATS, cropParams, pumpFlowLph, pumpHoursFor, indexTrend, ndmiAnomaly, NDVI_SATURATED, stageKc, uncInit, uncParams, uncStep, uncSummary, confidenceLevel, UNC_N, assimilateRadar, replayEnsemble, likelihoodWeights, rollingValidation, zscores,
           searchRadar, sceneRadar, radarSeries, radarTrend, radarBridge, radarRvi, toDb, radarNoiseDb, resetRadarToken, RADAR_BRIDGE_DAYS };
});
