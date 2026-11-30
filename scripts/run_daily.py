#!/usr/bin/env python3
"""AgriSat daily job (GitHub Actions) — the single place decisions are made.

  Sentinel-2 farm NDVI (Earth Engine) + Open-Meteo weather + confirmed irrigation + farmer events
    -> FAO-56 depletion per zone -> decision + run time -> data/decision.json, data/state.json, data/log.csv

The Pi gateway only EXECUTES data/decision.json (and stops if it is older than 48 h).
Config: config/farm_config.json.  Alerts: Telegram (TELEGRAM_TOKEN + TELEGRAM_CHAT_ID) or the Actions log.
"""
import csv
import io
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agrisat_model as M
import soil_estimate
import uncertainty as U
import assimilate as A
from netretry import retry
import sar_fetch

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("AGRISAT_DATA_DIR", ROOT / "data"))
CONFIG = ROOT / "config" / "farm_config.json"
IST = timezone(timedelta(hours=5, minutes=30))
LOG_COLUMNS = ["date", "zone", "rain_mm", "et0_mm", "ndvi_raw", "ndvi_interp", "ndvi_stale", "kc", "ks",
               "etc_mm", "dr_mm", "dr_pct", "raw_mm", "taw_mm", "irrigation_mm", "manual_events",
               "stress_flag", "decision_for", "decision", "reason", "run_min", "sat_soil_moisture", "note"]


def log(msg):
    print(f"[{datetime.now(IST):%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


# ── alerts (D4) ───────────────────────────────────────────────────────
def send_alert(message, alerts_out=None):
    """Telegram when configured, always visible in the Actions log. Says what failed and what happens instead."""
    print(f"::warning::{message}", flush=True)
    if alerts_out is not None:
        alerts_out.append(message)
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            data = urllib.parse.urlencode({"chat_id": chat, "text": f"AgriSat: {message}"}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=15)
        except Exception as exc:
            print(f"::warning::Telegram alert failed: {exc}", flush=True)


# ── inputs ────────────────────────────────────────────────────────────
def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default


def fetch_weather(cfg, past_days=7, forecast_days=3):
    """Open-Meteo daily ET0 + rain: past days feed the balance, forecast days feed the skip rule (D2)."""
    q = urllib.parse.urlencode({
        "latitude": cfg["farm"]["lat"], "longitude": cfg["farm"]["lng"],
        "daily": "precipitation_sum,et0_fao_evapotranspiration",
        "past_days": past_days, "forecast_days": forecast_days, "timezone": cfg["farm"]["timezone"]}, safe=",")
    def get():
        with urllib.request.urlopen("https://api.open-meteo.com/v1/forecast?" + q, timeout=30) as r:
            return json.load(r)
    raw = retry(get, what="Open-Meteo forecast")
    d = raw["daily"]
    days = {date.fromisoformat(t): {"rain": d["precipitation_sum"][i] or 0.0,
                                    "et0": d["et0_fao_evapotranspiration"][i] or 0.0}
            for i, t in enumerate(d["time"])}
    return days, raw


def fetch_weather_history(cfg, days=330, lag_days=6):
    """Past ET0 + rain from the Open-Meteo archive (needs ~5 days to settle); the recent days come from fetch_weather()."""
    end = datetime.now(IST).date() - timedelta(days=lag_days)
    q = urllib.parse.urlencode({
        "latitude": cfg["farm"]["lat"], "longitude": cfg["farm"]["lng"], "start_date": (end - timedelta(days=days)).isoformat(),
        "end_date": end.isoformat(), "daily": "precipitation_sum,et0_fao_evapotranspiration",
        "timezone": cfg["farm"]["timezone"]}, safe=",")
    def get():
        with urllib.request.urlopen("https://archive-api.open-meteo.com/v1/archive?" + q, timeout=60) as r:
            return json.load(r)["daily"]
    d = retry(get, what="Open-Meteo archive")
    return {date.fromisoformat(t): {"rain": d["precipitation_sum"][i] or 0.0, "et0": d["et0_fao_evapotranspiration"][i] or 0.0}
            for i, t in enumerate(d["time"])}


def update_sar_store(rows, keep_days=420):
    """Merge new Sentinel-1 rows into data/sar_series.json (append-only by date, trimmed to the last `keep_days`)."""
    path = DATA / "sar_series.json"
    old = {r["date"]: r for r in load_json(path, [])}
    old.update({r["date"]: r for r in rows})
    cutoff = (datetime.now(IST).date() - timedelta(days=keep_days)).isoformat()
    merged = [old[k] for k in sorted(old) if k >= cutoff]
    path.write_text(json.dumps(merged, indent=1) + "\n")
    return merged


def fetch_ndvi_series(ee, cfg, zones_geojson, days_back=120):
    """Clean-scene NDVI per date: median over the (inward-shrunk) farm polygon, SCL-masked.
    Scenes with fewer than min_clean_pixels clean pixels are skipped."""
    ncfg = cfg["ndvi"]
    geom = ee.Geometry(zones_geojson)
    try:
        shrunk = geom.buffer(-ncfg["shrink_m"])
        if shrunk.area(1).getInfo() < 100:            # too small to shrink (campus zones are tiny)
            shrunk = geom
    except Exception:
        shrunk = geom
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days_back)

    def mask(img):
        scl = img.select("SCL")
        clear = scl.neq(3).And(scl.neq(8)).And(scl.neq(9)).And(scl.neq(10)).And(scl.neq(11))
        return img.updateMask(clear)

    def per_scene(img):
        ndvi = img.normalizedDifference(["B8", "B4"]).rename("NDVI")
        stats = ndvi.reduceRegion(ee.Reducer.median().combine(ee.Reducer.count(), sharedInputs=True),
                                  shrunk, 10, maxPixels=1e8)
        return ee.Feature(None, {"date": img.date().format("YYYY-MM-dd"),
                                 "ndvi": stats.get("NDVI_median"), "n": stats.get("NDVI_count")})

    col = (ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED").filterBounds(shrunk)
           .filterDate(start.strftime("%Y-%m-%d"), (end + timedelta(days=1)).strftime("%Y-%m-%d"))
           .map(mask).map(per_scene))
    feats = col.getInfo()["features"]
    out = {}
    for f in feats:
        p = f["properties"]
        if p.get("ndvi") is not None and (p.get("n") or 0) >= ncfg["min_clean_pixels"]:
            out[date.fromisoformat(p["date"])] = float(p["ndvi"])
    return out


def verify_envelope(raw, key):
    """Return the inner dict if the HMAC-SHA256 signature matches `key`, else None."""
    import hashlib, hmac
    try:
        env = json.loads(raw)
        expect = hmac.new(key.encode(), env["m"].encode(), hashlib.sha256).hexdigest()
        return json.loads(env["m"]) if hmac.compare_digest(expect, str(env["sig"])) else None
    except Exception:
        return None


def read_confirmed_mqtt(cfg, wait_s=10):
    """Read the Pi's retained, signed confirmed-runs message from the public broker. Returns (runs, verified)."""
    m = cfg["inputs"].get("mqtt") or {}
    if not m.get("topic"):
        return [], False
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        send_alert("paho-mqtt missing: confirmed runs from the Pi cannot be read.")
        return [], False
    got = []
    def on_connect(c, *a):
        c.subscribe(m["topic"], qos=1)
    def on_message(c, u, msg):
        got.append(msg.payload)
    try:
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)        # paho >= 2
            client.on_connect = lambda c, u, f, rc, p=None: c.subscribe(m["topic"], qos=1)
        except AttributeError:
            client = mqtt.Client()                                          # paho 1.x
            client.on_connect = on_connect
        client.on_message = on_message
        client.connect(m.get("host", "broker.hivemq.com"), int(m.get("port", 1883)), 30)
        client.loop_start()
        t0 = datetime.now()
        while not got and (datetime.now() - t0).total_seconds() < wait_s:
            import time; time.sleep(0.5)
        client.loop_stop(); client.disconnect()
    except Exception as exc:
        send_alert(f"Could not reach the MQTT broker for confirmed runs ({exc}); using the stored record only.")
        return [], False
    if not got:
        return [], False
    key = os.environ.get("AGRISAT_CMD_KEY", "").strip()
    if key:
        doc = verify_envelope(got[-1], key)
        if doc is None:
            send_alert("Confirmed-runs message FAILED signature verification — ignored.")
            return [], False
        return doc.get("runs", []), True
    try:                                              # no key available: accept only after plausibility checks
        env = json.loads(got[-1]); return json.loads(env["m"]).get("runs", []), False
    except Exception:
        return [], False


def merge_confirmed(existing, incoming, today, zone_ids, max_daily_min):
    """Merge Pi totals into the stored record: the Pi is authoritative for each (date, zone) it reports.
    Implausible entries (future date, unknown zone, > daily cap, > 30 days old) are dropped."""
    merged = {(e["date"], int(e["zone"])): float(e["minutes"]) for e in existing}
    rejected = 0
    for e in incoming:
        try:
            d = date.fromisoformat(e["date"]); z = int(e["zone"]); m = float(e["minutes"])
        except Exception:
            rejected += 1; continue
        if d > today or (today - d).days > 30 or z not in zone_ids or not (0 <= m <= max_daily_min * 1.01):
            rejected += 1; continue
        merged[(e["date"], z)] = m
    out = [{"date": d, "zone": z, "minutes": round(m, 1), "source": "gateway"} for (d, z), m in sorted(merged.items())]
    return out, rejected


def load_events(cfg):
    """Confirmed runs (from the gateway) and farmer entries (CSV), per (date, zone)."""
    confirmed = {}
    stored = load_json(DATA / "confirmed_runs.json", [])
    incoming, verified = read_confirmed_mqtt(cfg)
    if incoming:
        stored, rejected = merge_confirmed(stored, incoming, datetime.now(IST).date(),
                                           [z["id"] for z in cfg["zones"]], cfg["irrigation"]["max_daily_min"])
        (DATA / "confirmed_runs.json").write_text(json.dumps(stored, indent=2) + "\n")
        log(f"confirmed runs from the Pi: {len(incoming)} received ({'signature OK' if verified else 'UNVERIFIED'}), {rejected} rejected")
        if not verified:
            send_alert("Confirmed runs were accepted WITHOUT signature verification (AGRISAT_CMD_KEY secret not set in the workflow).")
    for e in stored:
        k = (date.fromisoformat(e["date"]), int(e["zone"]))
        confirmed[k] = confirmed.get(k, 0.0) + float(e["minutes"])
    irrig_min, rain_override, notes = {}, {}, {}
    url = cfg["inputs"].get("farmer_events_csv_url")
    if url:
        try:
            def get_csv():
                with urllib.request.urlopen(url, timeout=20) as r:
                    return r.read().decode("utf-8")
            rows = list(csv.DictReader(io.StringIO(retry(get_csv, what="farmer events CSV"))))
            zone_ids = [z["id"] for z in cfg["zones"]]
            for row in rows:
                d = date.fromisoformat(row["date"].strip())
                zs = [int(row["zone"])] if (row.get("zone") or "").strip() else zone_ids
                val = float(row["value"])
                for z in zs:
                    if row["type"].strip() == "irrigated_min":
                        irrig_min[(d, z)] = irrig_min.get((d, z), 0.0) + val
                    elif row["type"].strip() == "rain_mm":
                        rain_override[d] = val
                    notes.setdefault((d, z), []).append(f'{row["type"].strip()}={val:g}')
        except Exception as exc:
            send_alert(f"Farmer events could not be read ({exc}); balance runs without them.")
    return confirmed, irrig_min, rain_override, notes


def build_forcing(zid, flow, start, end, weather, series, crop, ncfg, irr, confirmed, irrig_min, rain_override):
    """Daily drivers [(date, et0, kc, rain, irrigation_mm)] for one zone, start..end inclusive. Stops (returns the part after the
    last gap) if a day has no weather, so the replay never invents data."""
    out, day = [], start
    while day <= end:
        w = weather.get(day)
        if w is None:
            out = []
        else:
            kc, _, _ = M.daily_kc(series, day, crop, ncfg["stale_days"])
            mins = confirmed.get((day, zid), 0.0) + irrig_min.get((day, zid), 0.0)
            depth = M.irrigation_depth_from_minutes(mins, irr["efficiency"], *flow) if (mins and flow) else 0.0
            out.append((day, w["et0"], kc, rain_override.get(day, w["rain"]), depth))
        day += timedelta(days=1)
    return out


# ── core ──────────────────────────────────────────────────────────────
def run(cfg, state, weather, ndvi_series, events, today, history=None):
    """Pure orchestration step (no I/O): returns (new_state, decision, log_rows, alerts)."""
    alerts, rows = [], []
    soil, crop, irr, ncfg = dict(cfg["soil"]), cfg["crop"], cfg["irrigation"], cfg["ndvi"]
    est = state.get("soil_estimate")
    if est and soil.get("auto_estimate") and not soil.get("calibrated"):
        soil.update(theta_fc=est["theta_fc"], theta_wp=est["theta_wp"], source=est["source"])   # automatic ESTIMATE
    taw = M.taw_mm(soil["theta_fc"], soil["theta_wp"], soil["root_depth_m"])
    p = crop["p"]
    raw = M.raw_mm(p, taw)
    confirmed, irrig_min, rain_override, notes = events
    zones = cfg["zones"]

    series = {date.fromisoformat(k): v for k, v in state.get("ndvi_series", {}).items()}
    series.update(ndvi_series)
    series = {d: v for d, v in series.items() if (today - d).days <= 200}

    # which days to balance: after the last processed day, up to yesterday
    yesterday = today - timedelta(days=1)
    last = date.fromisoformat(state["date"]) if state.get("date") else None
    if last is None:
        start = date.fromisoformat(cfg["start"]["date"]) if cfg["start"].get("date") else yesterday
        dr = {z["id"]: float(cfg["start"].get("depletion_mm", 0.0)) for z in zones}
        anchor_missing = cfg["start"].get("date") is None
    else:
        start = last + timedelta(days=1)
        dr = {int(k): v for k, v in state["dr"].items()}
        anchor_missing = False
    first_available = min(weather)
    if start < first_available:
        alerts.append(f"Weather history only reaches {first_available}; days {start}..{first_available - timedelta(days=1)} "
                      "were not balanced (job did not run). Check the soil with a sample and set config.start.")
        start = first_available

    # uncertainty ensemble: the same balance run 200 times with plausible input errors (see scripts/uncertainty.py)
    soil_cal, crop_conf = bool(soil.get("calibrated")), bool(crop.get("confirmed"))
    sd = U.priors(soil_cal, crop_conf)
    base = {"theta_fc": soil["theta_fc"], "theta_wp": soil["theta_wp"], "root_depth_m": soil["root_depth_m"], "p": p}
    init_sd = U.INIT_SD["no_anchor"] if anchor_missing else (U.INIT_SD["anchored"] if soil_cal else U.INIT_SD["default"])
    saved = (state.get("ensemble") or {}).get("dr", {})
    ens = {z["id"]: (saved[str(z["id"])] if len(saved.get(str(z["id"]), [])) == U.N_MEMBERS
                     else U.init_members(dr[z["id"]], base, sd, init_sd)) for z in zones}

    day, last_kc, last_ndvi, last_stale = start, None, None, False
    while day <= yesterday:
        w = weather.get(day)
        if w is None:
            alerts.append(f"No weather for {day}; balance stopped before it.")
            break
        kc, ndvi, stale = M.daily_kc(series, day, crop, ncfg["stale_days"])
        rain = rain_override.get(day, w["rain"])
        for z in zones:
            zid = z["id"]
            fl = M.zone_flow(z)
            mins = confirmed.get((day, zid), 0.0) + irrig_min.get((day, zid), 0.0)
            depth = M.irrigation_depth_from_minutes(mins, irr["efficiency"], *fl) if (mins and fl) else 0.0
            dr[zid], etc, ks, _ = M.update_depletion(dr[zid], w["et0"], kc, rain, depth, taw, p,
                                                     irr["effective_rain"]["min_mm"], irr["effective_rain"]["fraction"])
            ens[zid] = U.step(ens[zid], base, sd, w["et0"], kc, rain, depth,
                              irr["effective_rain"]["min_mm"], irr["effective_rain"]["fraction"])
            rows.append({"date": day.isoformat(), "zone": zid, "rain_mm": round(rain, 2), "et0_mm": round(w["et0"], 2),
                         "ndvi_raw": round(series[day], 4) if day in series else "",
                         "ndvi_interp": round(ndvi, 4) if ndvi is not None else "", "ndvi_stale": int(stale),
                         "kc": round(kc, 3), "ks": round(ks, 3), "etc_mm": round(etc, 2), "dr_mm": round(dr[zid], 2),
                         "dr_pct": round(100 * dr[zid] / taw, 1), "raw_mm": round(raw, 1), "taw_mm": round(taw, 1),
                         "irrigation_mm": round(depth, 2), "manual_events": ";".join(notes.get((day, zid), [])),
                         "sat_soil_moisture": ""})
        last_kc, last_ndvi, last_stale = kc, ndvi, stale
        day += timedelta(days=1)
    balanced_to = day - timedelta(days=1)

    # alerts: stale imagery / unconfirmed runs
    clean_dates = [d for d in series if d <= today]
    age = (today - max(clean_dates)).days if clean_dates else None
    if age is None or age >= ncfg["alert_days"]:
        alerts.append(f"No clean Sentinel-2 scene for {age if age is not None else 'ever'} days — "
                      f"using {'stage curve' if (age is None or age > ncfg['stale_days']) else 'held NDVI'}.")
    prev = state.get("last_decision") or {}
    for zid, mins in (prev.get("runs") or {}).items():
        if mins and not confirmed.get((date.fromisoformat(prev["date"]), int(zid))):
            alerts.append(f"Zone {zid}: {mins:.0f} min was commanded on {prev['date']} but never confirmed — "
                          "counted as 0 irrigation.")

    # decision for today
    fwd = sum(weather[today + timedelta(days=i)]["rain"] for i in range(0, 2) if (today + timedelta(days=i)) in weather)
    recent_rain = sum(weather[d]["rain"] for d in weather if d <= yesterday and (today - d).days <= 14)
    senescent = bool(crop.get("senescence_dap") and crop.get("planting_date") and
                     (today - date.fromisoformat(crop["planting_date"])).days >= crop["senescence_dap"])
    stress = M.ndvi_stress_flag(series, recent_rain, ncfg["stress_noise"], ncfg["stress_scenes"], senescent=senescent)
    missing = []
    if not soil.get("calibrated"): missing.append("soil.calibrated (theta_fc/theta_wp are " + ("SoilGrids+Saxton-Rawls estimates" if est and soil.get("auto_estimate") else "textbook estimates") + ")")
    if not crop.get("confirmed"): missing.append("crop.confirmed (Kcb/p/Zr are estimates)")
    if anchor_missing: missing.append("start (no soil-sample anchor: depletion assumed 0 at first run)")
    if any(not (z.get("area_m2") and z.get("flow_lph")) for z in zones):
        missing.append("zones.area_m2 + flow_lph (using the 3 mm/h rate estimate)")

    # satellite self-correction: weight the ensemble members by how well their wet/dry history follows Sentinel-1 radar
    acfg = cfg.get("assimilation", {})
    a_mode = acfg.get("mode", "auto")
    a_window = int(acfg.get("window_days", 300))
    params = [U.member_params(i, base, sd) for i in range(U.N_MEMBERS)]
    assim = {}
    if history and history.get("sar") and a_mode != "off":
        wx_all = dict(history.get("weather") or {}); wx_all.update(weather)
        for z in zones:
            fl_z = M.zone_flow(z)
            forcing = build_forcing(z["id"], fl_z, yesterday - timedelta(days=a_window), yesterday, wx_all, series, crop, ncfg,
                                    irr, confirmed, irrig_min, rain_override)
            if len(forcing) < A.SPINUP_DAYS + 30:
                alerts.append(f"Radar check skipped for zone {z['id']}: only {len(forcing)} consecutive days of weather history.")
                continue
            anchor = None
            if cfg["start"].get("date"):          # the owner's known starting state: the radar check must respect it too
                a_day = date.fromisoformat(cfg["start"]["date"])
                if forcing[0][0] <= a_day <= forcing[-1][0]:
                    anchor = (a_day, float(cfg["start"].get("depletion_mm", 0.0)), U.INIT_SD["anchored"])
            assim[z["id"]] = A.assimilate(forcing, params, history["sar"], today, a_window, a_mode, anchor)

    dec_zones, sequence, runs = [], [], {}
    zones_changed = []
    for z in zones:
        zid = z["id"]; d_mm = dr.get(zid, 0.0)
        decision, reason = M.decide(d_mm, taw, p, stress, fwd, irr["rain_skip_mm"], irr["stress_trigger_fraction_of_raw"])
        minutes = 0.0
        fl = M.zone_flow(z)
        if decision == "IRRIGATE":
            if fl is None:
                minutes, reason = None, reason + " — NO run time: set area_m2+flow_lph or rate_mm_hr"
            else:
                minutes = M.run_time_minutes(d_mm, irr["efficiency"], fl[0], fl[1], irr["max_run_min"], irr["min_run_min"])
                minutes = min(minutes, irr["max_daily_min"])
                if minutes == 0:
                    decision, reason = "NO_RUN", reason + f" — run under {irr['min_run_min']} min, carried over"
        unc = U.summarize(ens[zid], base, sd, stress, fwd, irr["rain_skip_mm"], irr["stress_trigger_fraction_of_raw"],
                          irr["efficiency"], fl, irr["max_run_min"], irr["min_run_min"], decision)
        a = assim.get(zid)
        if a and a["weights"] and a["final_dr"]:
            post = U.summarize(a["final_dr"], base, sd, stress, fwd, irr["rain_skip_mm"], irr["stress_trigger_fraction_of_raw"],
                               irr["efficiency"], fl, irr["max_run_min"], irr["min_run_min"], decision, weights=a["weights"], params=params)
            would = "SKIP_RAIN" if decision == "SKIP_RAIN" else ("IRRIGATE" if post["p_irrigate"] >= 0.5 else "NO_RUN")
            if a["status"] == "active":
                if would != decision:
                    zones_changed.append(zid)
                    reason += f" — radar check: {round(100 * (post['p_irrigate'] if would == 'IRRIGATE' else 1 - post['p_irrigate']))}% of radar-matched model runs say {'water is needed' if would == 'IRRIGATE' else 'no water is needed'}"
                    decision = would
                    if would == "IRRIGATE":
                        minutes = None if fl is None else min(post.get("run_minutes_p50", 0.0), irr["max_daily_min"])
                    else:
                        minutes = 0.0
                elif decision == "IRRIGATE" and fl is not None and post.get("run_minutes_p50"):
                    minutes = min(post["run_minutes_p50"], irr["max_daily_min"])      # amount corrected by the radar-matched runs
                if decision == "IRRIGATE" and minutes is not None and minutes < irr["min_run_min"]:
                    decision, minutes = "NO_RUN", 0.0
                    reason += f" — corrected run is under {irr['min_run_min']} min, carried over"
                post["agrees_with_decision"] = True
                post["radar_corrected"] = True
                unc = post
            else:
                unc["shadow"] = {"p_irrigate": post["p_irrigate"], "would_decide": would,
                                 "would_run_minutes": post.get("run_minutes_p50")}
        if minutes:
            sequence.append(zid); runs[str(zid)] = round(minutes, 1)
        dec_zones.append({"id": zid, "name": z["name"], "dr_mm": round(d_mm, 2), "raw_mm": round(raw, 1),
                          "taw_mm": round(taw, 1), "dr_pct": round(100 * d_mm / taw, 1),
                          "decision": decision, "reason": reason,
                          "run_minutes": None if minutes is None else round(minutes, 1),
                          "uncertainty": unc})
        for r in reversed(rows):
            if r["zone"] == zid and "decision" not in r:
                r.update(stress_flag=int(stress), decision_for=today.isoformat(), decision=decision,
                         reason=reason, run_min="" if minutes is None else round(minutes, 1), note="")
                break
    # farm-level sentence: describe the LEAST certain zone (that is the one the farmer should be careful about)
    least = min((z["uncertainty"] for z in dec_zones), key=lambda u: max(u["p_irrigate"], 1 - u["p_irrigate"]), default=None)
    farm_unc = U.explain(least["confidence"], least["p_irrigate"], soil_cal, crop_conf) if least else None
    now = datetime.now(timezone.utc)
    decision_doc = {
        "generated_at": now.isoformat(timespec="seconds"), "valid_until": (now + timedelta(hours=48)).isoformat(timespec="seconds"),
        "date": today.isoformat(), "calibrated": not missing, "missing_inputs": missing,
        "farm": {"ndvi": None if last_ndvi is None else round(last_ndvi, 4), "kc": None if last_kc is None else round(last_kc, 3),
                 "ndvi_stale": bool(last_stale), "ndvi_age_days": age, "stress_flag": stress,
                 "forecast_rain_mm_48h": round(fwd, 1), "balanced_to": balanced_to.isoformat()},
        "limits": {"min_run_min": irr["min_run_min"], "max_run_min": irr["max_run_min"], "max_daily_min": irr["max_daily_min"]},
        "soil": {"theta_fc": soil["theta_fc"], "theta_wp": soil["theta_wp"], "root_depth_m": soil["root_depth_m"], "p": p,
                 "source": soil.get("source", "config")},
        "uncertainty": {"members": U.N_MEMBERS, "soil_measured": soil_cal, "crop_confirmed": crop_conf,
                        "assumed_error_1sigma": sd, "summary": farm_unc},
        "assimilation": (dict(next(iter(assim.values()))["report"], zones_changed=zones_changed) if assim else
                         {"status": "off" if a_mode == "off" or not (history and history.get("sar")) else "unavailable",
                          "message": "no radar data this run: decisions use the model alone"}),
        "zones": dec_zones, "sequence": sequence}
    new_state = {"updated": now.isoformat(timespec="seconds"), "date": balanced_to.isoformat(),
                 "dr": {str(k): round(v, 3) for k, v in dr.items()},
                 "ndvi_series": {d.isoformat(): round(v, 4) for d, v in sorted(series.items())},
                 "last_scene_date": max(clean_dates).isoformat() if clean_dates else None,
                 "ndvi_stale": bool(last_stale), "last_decision": {"date": today.isoformat(), "runs": runs},
                 "ensemble": {"n": U.N_MEMBERS, "dr": {str(k): v for k, v in ens.items()}}}
    if state.get("soil_estimate"):
        new_state["soil_estimate"] = state["soil_estimate"]
    return new_state, decision_doc, rows, alerts


# ── I/O wrapper ───────────────────────────────────────────────────────
def append_log(rows):
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "log.csv"
    existing = set()
    if path.exists():
        with open(path, newline="") as fh:
            existing = {(r["date"], r["zone"]) for r in csv.DictReader(fh)}
    new = [r for r in rows if (r["date"], str(r["zone"])) not in existing]   # append-only, never overwrite a day
    with open(path, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_COLUMNS)
        if not existing and not path.stat().st_size:
            w.writeheader()
        for r in new:
            w.writerow({c: r.get(c, "") for c in LOG_COLUMNS})
    return len(new)


def main():
    cfg = load_json(CONFIG, None)
    if cfg is None:
        sys.exit(f"Missing/invalid {CONFIG}")
    today = datetime.now(IST).date()
    DATA.mkdir(parents=True, exist_ok=True)
    state = load_json(DATA / "state.json", {})
    try:
        weather, raw = fetch_weather(cfg)
        (DATA / "raw").mkdir(exist_ok=True)
        (DATA / "raw" / f"weather_{today}.json").write_text(json.dumps(raw))
    except Exception as exc:
        send_alert(f"Weather call failed ({exc}); no new decision was written — the gateway keeps the previous one until it is 48 h old.")
        raise
    ndvi_series = {}
    ee = zones_geojson = None
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import ndvi_pipeline as P
        ee = P.init_earth_engine()
        zones_geojson = P.farm_geojson()
        ndvi_series = retry(lambda: fetch_ndvi_series(ee, cfg, zones_geojson, days_back=330), what="Earth Engine NDVI")
        log(f"{len(ndvi_series)} clean scenes in the last 330 days")
    except Exception as exc:
        send_alert(f"Earth Engine NDVI failed ({exc}); using the stored NDVI history / stage curve.")
    history = {"weather": {}, "sar": load_json(DATA / "sar_series.json", [])}
    try:
        if ee is not None and zones_geojson is not None and cfg.get("assimilation", {}).get("mode", "auto") != "off":
            new_rows = retry(lambda: sar_fetch.fetch_sar_series(ee, zones_geojson, days_back=330), what="Sentinel-1 radar")
            history["sar"] = update_sar_store(new_rows)
            log(f"{len(new_rows)} Sentinel-1 passes in the last 330 days ({len(history['sar'])} stored)")
    except Exception as exc:
        send_alert(f"Sentinel-1 radar fetch failed ({exc}); using the stored radar series.")
    try:
        history["weather"] = fetch_weather_history(cfg)
    except Exception as exc:
        send_alert(f"Weather history failed ({exc}); the radar check will be skipped this run.")
        history["sar"] = []
    soil = cfg["soil"]
    if soil.get("auto_estimate") and not soil.get("calibrated"):
        est = state.get("soil_estimate")
        stale = (not est) or (today - date.fromisoformat(est["fetched"])).days > 60
        if stale:
            try:
                new = soil_estimate.estimate(cfg["farm"]["lat"], cfg["farm"]["lng"], soil["root_depth_m"])
                new["fetched"] = today.isoformat()
                state["soil_estimate"] = new
                log(f"soil estimate: FC {new['theta_fc']} WP {new['theta_wp']} (sand {new['sand']}, clay {new['clay']}, OM {new['om_pct']}%)")
            except Exception as exc:
                send_alert(f"Soil estimate from SoilGrids failed ({exc}); using {'the cached estimate' if est else 'the config values'}.")
    new_state, decision, rows, alerts = run(cfg, state, weather, ndvi_series, load_events(cfg), today, history)
    for a in alerts:
        send_alert(a)
    n = append_log(rows)
    (DATA / "state.json").write_text(json.dumps(new_state, indent=2) + "\n")
    (DATA / "decision.json").write_text(json.dumps(decision, indent=2) + "\n")
    log(f"decision for {today}: {[(z['id'], z['decision'], z['run_minutes']) for z in decision['zones']]}  "
        f"calibrated={decision['calibrated']}  log rows +{n}")


if __name__ == "__main__":
    main()
