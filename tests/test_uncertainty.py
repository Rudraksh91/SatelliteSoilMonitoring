"""Tests for scripts/uncertainty.py (the 200-run ensemble that gives every decision a probability and a confidence).
Run: python3 tests/test_uncertainty.py   (no network)"""
import sys, json, copy
from datetime import date, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import agrisat_model as M
import uncertainty as U
import run_daily as R

n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

base = {"theta_fc": 0.37, "theta_wp": 0.24, "root_depth_m": 0.4, "p": 0.5}
est, meas = U.priors(False, False), U.priors(True, True)
IRR = dict(rain_skip_mm=10, stress_fraction=0.7, efficiency=0.88, flow=(1.0, 3.0), max_min=120, min_min=10)

def summ(members, sd=est, stress=False, fwd=0.0):
    return U.summarize(members, base, sd, stress, fwd, IRR["rain_skip_mm"], IRR["stress_fraction"], IRR["efficiency"],
                       IRR["flow"], IRR["max_min"], IRR["min_min"], "IRRIGATE")

# determinism and bounds
a, b = U.init_members(20.0, base, est, 0.10), U.init_members(20.0, base, est, 0.10)
check("same inputs give the same ensemble (reproducible, testable)", a == b and len(a) == U.N_MEMBERS)
pars = [U.member_params(i, base, est) for i in range(U.N_MEMBERS)]
check("every member is physically sane (TAW > 0, p in 0.2-0.7)", all(p["taw"] > 5 and 0.2 <= p["p"] <= 0.7 for p in pars))
check("members never leave 0..their own TAW", all(0 <= d <= pr["taw"] + 1e-3 for d, pr in zip(a, pars)))

# the answer follows the evidence
dry = U.init_members(50.0, base, est, 0.10)      # nearly at wilting point
wet = U.init_members(2.0, base, est, 0.10)       # near field capacity
mid = U.init_members(26.4, base, est, 0.10)      # exactly at the nominal RAW
sd_, sw_, sm_ = summ(dry), summ(wet), summ(mid)
check("a clearly dry field: ~100% sure it needs water -> HIGH", sd_["p_irrigate"] >= 0.95 and sd_["confidence"] == "HIGH")
check("a clearly wet field: ~0% -> HIGH confidence it does NOT", sw_["p_irrigate"] <= 0.05 and sw_["confidence"] == "HIGH")
check("a borderline field is honestly LOW/MEDIUM, not falsely sure", sm_["confidence"] in ("LOW", "MEDIUM") and 0.2 < sm_["p_irrigate"] < 0.8)
check("forecast rain above the skip limit -> every member says no irrigation", summ(dry, fwd=15.0)["p_irrigate"] == 0.0)
check("run-time range is ordered p10 <= p50 <= p90",
      sd_["run_minutes_p10"] <= sd_["run_minutes_p50"] <= sd_["run_minutes_p90"] and sm_["dr_mm_p10"] <= sm_["dr_mm_p50"] <= sm_["dr_mm_p90"])

# confidence is earned by measuring
def spread(sd):
    m = U.init_members(26.4, base, sd, 0.04)
    for _ in range(10): m = U.step(m, base, sd, 5.0, 0.7, 0.0, 0.0, 5.0, 0.8)
    return U.percentile(m, 0.9) - U.percentile(m, 0.1)
check("measured soil + confirmed crop shrinks the uncertainty (confidence is earned)", spread(meas) < 0.6 * spread(est))
check("priors only tighten what was really measured",
      U.priors(True, False)["fc"] < est["fc"] and U.priors(True, False)["kc"] == est["kc"] and U.priors(False, True)["kc"] < est["kc"])

# members respond to irrigation like the nominal model
m = U.init_members(40.0, base, meas, 0.04)
m2 = U.step(m, base, meas, 4.0, 0.7, 0.0, 30.0, 5.0, 0.8)
check("a confirmed 30 mm irrigation lowers depletion in the whole ensemble", U.percentile(m2, 0.5) < U.percentile(m, 0.5) - 20)
check("confidence labels: 0.95->HIGH, 0.8->MEDIUM, 0.6->LOW, 0.05->HIGH",
      [U.confidence_level(x) for x in (0.95, 0.8, 0.6, 0.05)] == ["HIGH", "MEDIUM", "LOW", "HIGH"])

# end to end through run_daily.run
cfg = json.loads((ROOT / "config" / "farm_config.json").read_text())
cfg["zones"] = [{"id": 1, "name": "Z1", "area_m2": 100, "flow_lph": 2000}]
cfg["start"] = {"date": "2026-11-13", "depletion_mm": 0.0}
today = date(2026, 11, 20)
wx = {today - timedelta(days=i): {"rain": 0.0, "et0": 7.0} for i in range(7, -4, -1)}
st, dec, rows, al = R.run(cfg, {}, wx, {}, ({}, {}, {}, {}), today)
u = dec["zones"][0]["uncertainty"]
check("decision.json carries probability, range and confidence per zone", {"p_irrigate", "confidence", "dr_mm_p50", "run_minutes_p50"} <= set(u))
check("uncalibrated config -> says so in the farm-level sentence", "estimates" in dec["uncertainty"]["summary"] and dec["uncertainty"]["members"] == 200)
check("the ensemble is saved in state.json (200 members per zone)", len(st["ensemble"]["dr"]["1"]) == 200)
st2, dec2, *_ = R.run(cfg, st, wx, {}, ({}, {}, {}, {}), today)
check("a second run the same day keeps the ensemble unchanged", st2["ensemble"] == st["ensemble"])
cfg_cal = copy.deepcopy(cfg); cfg_cal["soil"]["calibrated"] = cfg_cal["crop"]["confirmed"] = True
_, dec3, *_ = R.run(cfg_cal, {}, wx, {}, ({}, {}, {}, {}), today)
span = lambda d: d["zones"][0]["uncertainty"]["dr_mm_p90"] - d["zones"][0]["uncertainty"]["dr_mm_p10"]
check("calibrating the soil in the config narrows the reported range", span(dec3) < span(dec))
print(f"\n{n} checks passed (uncertainty)")
