"""Uncertainty engine: a 200-member ensemble of the water balance, so every decision says HOW SURE it is.

Why: with no sensors, the soil and crop numbers are estimates (SoilGrids + Saxton-Rawls, FAO-56 tables). A single
deterministic number hides that. Here each ensemble member is the SAME water balance run with a slightly different, plausible
soil / crop / weather error. The spread of the members tells the farmer:
    * how likely the field really needs water today              (p_irrigate)
    * the range of minutes that would be right                    (run_minutes p10 / p50 / p90)
    * a plain confidence level                                    (HIGH / MEDIUM / LOW) and the reasons

The ensemble shrinks automatically when the owner calibrates the soil or confirms the crop (priors tighten), so confidence
is EARNED from real measurements instead of claimed. Pure functions, stdlib only, deterministic (fixed seeds), unit-tested.
"""
import random

import agrisat_model as M

N_MEMBERS = 200

# 1-sigma errors of the inputs. Soil: Saxton-Rawls (2006) RMSE is roughly 0.03-0.05 m3/m3 on FC/WP; FAO-56 table Kc/p are
# +-10-20 %; Open-Meteo ET0 / rain have no gauge on this farm. "measured" values are used once the owner has confirmed them.
SD_ESTIMATED = {"fc": 0.040, "wp": 0.030, "zr": 0.20, "p": 0.08, "kc": 0.10, "et0": 0.08, "rain": 0.15}
SD_MEASURED  = {"fc": 0.010, "wp": 0.008, "zr": 0.08, "p": 0.04, "kc": 0.05, "et0": 0.08, "rain": 0.15}
# starting spread of depletion as a fraction of TAW (how well do we know today's soil water?)
INIT_SD = {"anchored": 0.04, "default": 0.10, "no_anchor": 0.15}


def priors(soil_calibrated, crop_confirmed):
    """Tighten each input's error only for what has really been measured/confirmed."""
    sd = dict(SD_ESTIMATED)
    if soil_calibrated:
        sd.update(fc=SD_MEASURED["fc"], wp=SD_MEASURED["wp"], zr=SD_MEASURED["zr"])
    if crop_confirmed:
        sd.update(p=SD_MEASURED["p"], kc=SD_MEASURED["kc"])
    return sd


def _rng(i, salt=0):
    return random.Random(1000003 * (i + 1) + salt)


def member_params(i, base, sd):
    """Deterministic parameters of ensemble member i around the base (nominal) values."""
    r = _rng(i)
    fc = min(max(base["theta_fc"] + r.gauss(0, sd["fc"]), 0.10), 0.55)
    wp = min(max(base["theta_wp"] + r.gauss(0, sd["wp"]), 0.03), fc - 0.04)
    zr = min(max(base["root_depth_m"] * max(0.2, 1 + r.gauss(0, sd["zr"])), 0.15), 1.5)
    p = min(max(base["p"] + r.gauss(0, sd["p"]), 0.20), 0.70)
    return {"taw": M.taw_mm(fc, wp, zr), "p": p,
            "kc": max(0.5, 1 + r.gauss(0, sd["kc"])),
            "et0": max(0.5, 1 + r.gauss(0, sd["et0"])),
            "rain": max(0.3, 1 + r.gauss(0, sd["rain"]))}


def init_members(dr_nominal, base, sd, init_sd):
    """Starting depletion of every member: the nominal value plus the uncertainty about today's soil water."""
    out = []
    for i in range(N_MEMBERS):
        pr = member_params(i, base, sd)
        out.append(round(min(max(dr_nominal + _rng(i, 77).gauss(0, init_sd * pr["taw"]), 0.0), pr["taw"]), 3))
    return out


def step(members, base, sd, et0, kc, rain, irrigation_mm, rain_min, rain_fraction):
    """Advance every member by one day with its own parameters (same irrigation depth: that is a measurement)."""
    out = []
    for i, dr in enumerate(members):
        pr = member_params(i, base, sd)
        new, *_ = M.update_depletion(dr, et0 * pr["et0"], min(kc * pr["kc"], 1.3), rain * pr["rain"], irrigation_mm,
                                     pr["taw"], pr["p"], rain_min, rain_fraction)
        out.append(round(new, 3))
    return out


def percentile(values, q):
    v = sorted(values)
    if not v:
        return None
    pos = (len(v) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def confidence_level(p_irrigate):
    agreement = max(p_irrigate, 1.0 - p_irrigate)
    if agreement >= 0.90:
        return "HIGH"
    return "MEDIUM" if agreement >= 0.75 else "LOW"


def summarize(members, base, sd, stress_flag, forecast_rain_mm, rain_skip_mm, stress_fraction,
              efficiency, flow, max_min, min_min, nominal_decision):
    """What the ensemble says for one zone today. `flow` = (area_m2, flow_lph) or None."""
    n_irrigate, minutes, drs = 0, [], []
    for i, dr in enumerate(members):
        pr = member_params(i, base, sd)
        decision, _ = M.decide(dr, pr["taw"], pr["p"], stress_flag, forecast_rain_mm, rain_skip_mm, stress_fraction)
        drs.append(dr)
        need = decision == "IRRIGATE"
        n_irrigate += need
        if flow:
            minutes.append(M.run_time_minutes(dr, efficiency, flow[0], flow[1], max_min, min_min) if need else 0.0)
    p = n_irrigate / len(members)
    level = confidence_level(p)
    out = {"p_irrigate": round(p, 2), "confidence": level,
           "agrees_with_decision": (p >= 0.5) == (nominal_decision == "IRRIGATE"),
           "dr_mm_p10": round(percentile(drs, 0.10), 1), "dr_mm_p50": round(percentile(drs, 0.50), 1),
           "dr_mm_p90": round(percentile(drs, 0.90), 1)}
    if flow:
        needed = [m for m in minutes if m > 0]
        out.update(run_minutes_p10=round(percentile(needed, 0.10), 1) if needed else 0.0,
                   run_minutes_p50=round(percentile(needed, 0.50), 1) if needed else 0.0,
                   run_minutes_p90=round(percentile(needed, 0.90), 1) if needed else 0.0)
    return out


def explain(level, p, calibrated_soil, crop_confirmed):
    """One honest sentence about why the confidence is what it is (English; the apps translate the codes)."""
    reasons = []
    if not calibrated_soil:
        reasons.append("soil values are estimates")
    if not crop_confirmed:
        reasons.append("crop values are table estimates")
    why = " and ".join(reasons) if reasons else "inputs are measured"
    return f"{level}: {round(max(p, 1 - p) * 100)}% of {N_MEMBERS} model runs agree ({why})"
