"""Sentinel-1 radar backscatter for the farm (cloud-independent): one mean VV / VH value per acquisition.

Uses Earth Engine's COPERNICUS/S1_GRD (IW mode, already calibrated; values are in dB). The mean is taken in LINEAR power and
converted back to dB (averaging dB values is biased). Only the one orbit track the farm is seen from most often is kept, so
every value has the same viewing geometry and the series is comparable over time (a different incidence angle alone can shift
VV by several dB)."""
import math
from collections import Counter
from datetime import datetime, timedelta, timezone


def dominant_track(rows):
    """Keep the rows of the most frequent (relative orbit, pass direction): same geometry => comparable values."""
    if not rows:
        return []
    key = Counter((r["orbit"], r["pass"]) for r in rows).most_common(1)[0][0]
    return [r for r in rows if (r["orbit"], r["pass"]) == key]


def fetch_sar_series(ee, geojson, days_back=210):
    """[{date, vv_db, vh_db, orbit, pass, n}] sorted by date. Raises on Earth Engine errors (caller decides what to do)."""
    geom = ee.Geometry(geojson)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days_back)
    col = (ee.ImageCollection("COPERNICUS/S1_GRD").filterBounds(geom)
           .filterDate(start.strftime("%Y-%m-%d"), (end + timedelta(days=1)).strftime("%Y-%m-%d"))
           .filter(ee.Filter.eq("instrumentMode", "IW"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VV"))
           .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH")))

    def per_scene(img):
        lin = ee.Image(10).pow(img.select(["VV", "VH"]).divide(10))
        st = lin.reduceRegion(ee.Reducer.mean().combine(ee.Reducer.count(), sharedInputs=True), geom, 10, maxPixels=1e8)
        return ee.Feature(None, {"date": img.date().format("YYYY-MM-dd"), "vv": st.get("VV_mean"), "vh": st.get("VH_mean"),
                                 "n": st.get("VV_count"), "orbit": img.get("relativeOrbitNumber_start"),
                                 "pass": img.get("orbitProperties_pass")})

    rows = []
    for f in col.map(per_scene).getInfo()["features"]:
        p = f["properties"]
        if p.get("vv") and p.get("vh") and (p.get("n") or 0) >= 4:
            rows.append({"date": p["date"], "vv_db": round(10 * math.log10(p["vv"]), 3), "vh_db": round(10 * math.log10(p["vh"]), 3),
                         "orbit": p["orbit"], "pass": p["pass"], "n": int(p["n"])})
    return sorted(dominant_track(rows), key=lambda r: r["date"])
