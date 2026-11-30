"""Satellite self-correction: let Sentinel-1 radar check, and then correct, the water-balance model.

The model predicts how much plant-available water is left in the root zone every day. Radar backscatter (cloud-independent, every
12 days) rises when the ground is wetter. We do not need to know the exact radar-to-moisture relation: we only ask which of the
200 ensemble members (each a plausible soil / crop / weather error, see uncertainty.py) has a wet-and-dry history that RISES AND
FALLS WITH THE RADAR. Those members get more weight; the others less. This is a particle filter with a rank-style likelihood:
both the member's saturation series and the radar series are standardised (z-scores), so an unknown calibration offset and gain
cancel out.

It is deliberately honest about its limits:
  * it never invents information: if the radar series carries no usable signal the weights stay nearly equal (high ESS);
  * the correction is only ACTIVE after it has proved itself on data it had not seen (rolling-origin test: for each new
    satellite pass, did the model say correctly whether the soil got wetter or drier?). Until then it runs in SHADOW mode and only
    reports what it would have changed;
  * unlogged irrigation looks like noise to it (the farm only knows about irrigation the Pi confirmed or the farmer entered).

Pure functions + stdlib only, deterministic, unit-tested with a synthetic "truth" the filter must recover.
"""
import math
from datetime import date, timedelta

import agrisat_model as M
import uncertainty as U

SPINUP_DAYS = 30          # the starting soil water is unknown: do not score the first month of the replay
MIN_SCENES = 8            # radar passes needed before the weights mean anything
SIGMA = 0.6               # radar + vegetation noise in standardised units (a perfect model still correlates only ~0.9)
MIN_ESS = 20.0            # never let fewer than ~20 effective members decide (temper the likelihood instead)
TIE_DB, TIE_SAT = 0.7, 0.03   # radar change below 0.7 dB / model change below 3 % saturation counts as "no change"
MIN_TESTS, MIN_HIT_RATE = 5, 0.70


def radar_index(row):
    """One number per pass: mean of VV and VH in dB (averaging the two channels reduces speckle noise)."""
    return (row["vv_db"] + row["vh_db"]) / 2.0


def zscores(xs):
    n = len(xs)
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / n)
    return [(x - m) / sd for x in xs] if sd > 1e-9 else None


def replay(forcing, params, init_frac, init_sd, anchor=None):
    """Run every member through the same days. forcing = [(date, et0, kc, rain, irrigation_mm)].
    `anchor` = (date, depletion_mm, sd_fraction_of_taw): a fact the owner entered (soil sample / known refill); at the start of
    that day every member is reset to it (plus the stated uncertainty), exactly like the plain model does.
    Returns (traj, final_dr): traj[i][date] = saturation 1 - Dr/TAW (1 = field capacity, 0 = wilting point)."""
    members = []
    for i, pr in enumerate(params):
        g = U._rng(i, 913).gauss(0, 1)
        members.append(min(max((1 - init_frac) * pr["taw"] + g * init_sd * pr["taw"], 0.0), pr["taw"]))
    traj = [dict() for _ in params]
    for day, et0, kc, rain, irr in forcing:
        if anchor and day == anchor[0]:
            for i, pr in enumerate(params):
                g = U._rng(i, 4711).gauss(0, 1)
                members[i] = min(max(anchor[1] + g * anchor[2] * pr["taw"], 0.0), pr["taw"])
        for i, pr in enumerate(params):
            dr, *_ = M.update_depletion(members[i], et0 * pr["et0"], min(kc * pr["kc"], 1.3), rain * pr["rain"], irr,
                                        pr["taw"], pr["p"])
            members[i] = dr
            traj[i][day] = 1.0 - dr / pr["taw"]
    return traj, [round(m, 3) for m in members]


def likelihood_weights(sat_at_obs, z_obs, sigma=SIGMA, min_ess=MIN_ESS):
    """Weight of each member from how well its standardised wetness series matches the radar's. Tempers sigma upward until
    the effective sample size is at least `min_ess` (so the filter can never collapse onto a handful of members)."""
    d = []
    for series in sat_at_obs:
        z = zscores(series)
        d.append(math.sqrt(sum((a - b) ** 2 for a, b in zip(z, z_obs)) / len(z_obs)) if z else 1.0)
    # Gaussian likelihood on the standardised misfit. Passes are not independent (neighbouring ones share weather and crop state),
    # so only half of them count as independent evidence: exp(-0.5 * (K/2) * d^2 / sigma^2).
    k_eff = max(1.0, len(z_obs) / 2.0)
    s = sigma
    for _ in range(40):
        w = [math.exp(-0.5 * k_eff * (di / s) ** 2) for di in d]
        tot = sum(w)
        if tot <= 0:
            s *= 1.5
            continue
        w = [x / tot for x in w]
        if 1.0 / sum(x * x for x in w) >= min_ess:
            return w, s
        s *= 1.25
    return [1.0 / len(d)] * len(d), s


def ess(weights):
    return 1.0 / sum(w * w for w in weights)


def wmean(values, w):
    return sum(v * x for v, x in zip(values, w))


def wsd(values, w):
    m = wmean(values, w)
    return math.sqrt(sum(x * (v - m) ** 2 for v, x in zip(values, w)))


def _sign_tests(obs_series, mean_sat_series):
    """Compare direction of change between consecutive passes. Ties (too small to call) are skipped."""
    hits = tests = 0
    for k in range(1, len(obs_series)):
        do, ds = obs_series[k] - obs_series[k - 1], mean_sat_series[k] - mean_sat_series[k - 1]
        if abs(do) < TIE_DB or abs(ds) < TIE_SAT:
            continue
        tests += 1
        hits += (do > 0) == (ds > 0)
    return hits, tests


def rolling_validation(sat_at_obs, obs_db, first_scored):
    """Out-of-sample check. For each pass k (from `first_scored`), weights are learned ONLY from passes before k; then we ask
    whether the weighted model and the plain (equal-weight) model got the direction of change into pass k right."""
    K = len(obs_db)
    hits_post = hits_prior = tests = 0
    for k in range(max(first_scored, MIN_SCENES), K):
        z_obs = zscores(obs_db[:k])
        if z_obs is None:
            continue
        pm = [sum(s[j] for s in sat_at_obs) / len(sat_at_obs) for j in range(k)]
        zp0 = zscores(pm)
        r0 = sum(x * y for x, y in zip(zp0, z_obs)) / k if zp0 else 0.0
        floor = len(sat_at_obs) * (0.9 - 0.8 * min(1.0, max(0.0, (r0 - 0.3) / 0.4)))     # same trust rule as assimilate()
        w, _ = likelihood_weights([s[:k] for s in sat_at_obs], z_obs, min_ess=max(MIN_ESS, floor))
        post_prev, post_now = wmean([s[k - 1] for s in sat_at_obs], w), wmean([s[k] for s in sat_at_obs], w)
        pri_prev = sum(s[k - 1] for s in sat_at_obs) / len(sat_at_obs)
        pri_now = sum(s[k] for s in sat_at_obs) / len(sat_at_obs)
        do = obs_db[k] - obs_db[k - 1]
        if abs(do) < TIE_DB or abs(post_now - post_prev) < TIE_SAT or abs(pri_now - pri_prev) < TIE_SAT:
            continue
        tests += 1
        hits_post += (do > 0) == (post_now > post_prev)
        hits_prior += (do > 0) == (pri_now > pri_prev)
    return {"tests": tests, "hits_posterior": hits_post, "hits_prior": hits_prior}


def assimilate(forcing, params, sar_rows, today, window_days=200, mode="auto", anchor=None):
    """Weights for one zone. forcing: [(date, et0, kc, rain, irr_mm)] covering the window up to yesterday.
    Returns {"status", "weights" (or None), "final_dr", "report"}. status: off | collecting | shadow | active."""
    report = {"mode": mode, "window_days": window_days}
    if mode == "off" or not forcing:
        return {"status": "off", "weights": None, "final_dr": None, "report": dict(report, status="off")}
    traj, final_dr = replay(forcing, params, init_frac=0.5, init_sd=0.25, anchor=anchor)
    first_scored = forcing[0][0] + timedelta(days=SPINUP_DAYS)
    obs = [(date.fromisoformat(r["date"]), radar_index(r)) for r in sar_rows
           if forcing[0][0] <= date.fromisoformat(r["date"]) <= forcing[-1][0]]
    scored = [(d, v) for d, v in obs if d >= first_scored]
    report["scenes_in_window"], report["scenes_scored"] = len(obs), len(scored)
    if len(scored) < MIN_SCENES:
        return {"status": "collecting", "weights": None, "final_dr": final_dr,
                "report": dict(report, status="collecting", needs=MIN_SCENES, message=f"collecting radar passes ({len(scored)}/{MIN_SCENES})")}
    obs_db = [v for _, v in scored]
    z_obs = zscores(obs_db)
    if z_obs is None:
        return {"status": "collecting", "weights": None, "final_dr": final_dr,
                "report": dict(report, status="collecting", message="radar series is flat: no information yet")}
    sat_at_obs = [[traj[i][d] for d, _ in scored] for i in range(len(params))]
    prior_mean = [sum(s[k] for s in sat_at_obs) / len(sat_at_obs) for k in range(len(scored))]
    # How much should the radar be believed? If the plain model already tracks it (r >= 0.7) the radar is informative and the
    # filter may sharpen to ~20 effective members; if not (r <= 0.3, e.g. pure noise) the weights stay nearly uniform.
    zp0 = zscores(prior_mean)
    r_prior = sum(x * y for x, y in zip(zp0, z_obs)) / len(z_obs) if zp0 else 0.0
    informative = min(1.0, max(0.0, (r_prior - 0.3) / 0.4))
    floor = len(params) * (0.9 - 0.8 * informative)
    w, sigma_used = likelihood_weights(sat_at_obs, z_obs, min_ess=max(MIN_ESS, floor))
    post_mean = [wmean([s[k] for s in sat_at_obs], w) for k in range(len(scored))]
    zp, zq = zscores(prior_mean), zscores(post_mean)
    corr = lambda a: round(sum(x * y for x, y in zip(a, z_obs)) / len(z_obs), 3) if a else None
    val = rolling_validation(sat_at_obs, obs_db, 0)
    hit = val["hits_posterior"] / val["tests"] if val["tests"] else None
    validated = bool(val["tests"] >= MIN_TESTS and hit >= MIN_HIT_RATE and val["hits_posterior"] >= val["hits_prior"])
    taw, pp = [pr["taw"] for pr in params], [pr["p"] for pr in params]
    prior_w = [1.0 / len(params)] * len(params)
    status = "active" if (validated and mode == "auto") else "shadow"
    report.update(status=status, validated=validated, validation=val,
                  hit_rate=None if hit is None else round(hit, 2),
                  ess=round(ess(w), 1), members=len(params), sigma_used=round(sigma_used, 2), radar_trust=round(informative, 2),
                  correlation_prior=corr(zp) if zp else None, correlation_posterior=corr(zq) if zq else None,
                  taw_mm={"prior": [round(wmean(taw, prior_w), 1), round(wsd(taw, prior_w), 1)],
                          "posterior": [round(wmean(taw, w), 1), round(wsd(taw, w), 1)]},
                  p_depletion={"prior": [round(wmean(pp, prior_w), 2), round(wsd(pp, prior_w), 2)],
                               "posterior": [round(wmean(pp, w), 2), round(wsd(pp, w), 2)]},
                  last_scene=scored[-1][0].isoformat(),
                  message=("radar-corrected (validated on unseen passes)" if status == "active" else
                           "shadow mode: radar check is running but not changing decisions yet"))
    return {"status": status, "weights": w, "final_dr": final_dr, "report": report}
