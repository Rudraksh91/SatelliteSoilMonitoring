"""Tests for scripts/assimilate.py and scripts/sar_fetch.py: the radar check that corrects the water-balance ensemble.
Run: python3 tests/test_assimilate.py   (no network, no Earth Engine; a synthetic 'truth' the filter must recover)"""
import copy, json, random, sys
from datetime import date, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import uncertainty as U
import assimilate as A
import sar_fetch as S
import run_daily as R

n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

base = {"theta_fc": 0.371, "theta_wp": 0.239, "root_depth_m": 0.4, "p": 0.5}
params = [U.member_params(i, base, U.priors(False, False)) for i in range(U.N_MEMBERS)]
rng = random.Random(5)
d0 = date(2026, 1, 1)
forcing = [(d0 + timedelta(days=k), 5.0 + rng.uniform(-1, 1), 0.8,
            (rng.choice([0, 0, 0, 0, 0, 0, 12, 25, 40]) if (k // 20) % 2 == 0 else 0.0), 0.0) for k in range(260)]
end = forcing[-1][0] + timedelta(days=1)

def radar_from(member, noise, seed=1):
    r = random.Random(seed)
    traj, _ = A.replay(forcing, [params[member]], 0.5, 0.25)
    out = []
    for k in range(0, 260, 6):
        d = forcing[k][0]; v = -12 + 6 * traj[0][d] + r.gauss(0, noise)
        out.append({"date": d.isoformat(), "vv_db": v + 1, "vh_db": v - 1})
    return out

# ── building blocks ──
check("a flat series cannot be standardised (no information)", A.zscores([-10.0] * 8) is None)
z = A.zscores([1, 2, 3, 4]); check("z-scores have mean 0 and unit spread", abs(sum(z)) < 1e-9 and abs(sum(x * x for x in z) / 4 - 1) < 1e-9)
w, s = A.likelihood_weights([[0, 1, 2, 3, 4, 5, 6, 7]] + [[7, 6, 5, 4, 3, 2, 1, 0]] * 199, A.zscores(list(range(8))))
check("the filter can never collapse: effective sample size stays >= 20 even for a sharp mismatch", A.ess(w) >= 19.9 and abs(sum(w) - 1) < 1e-9)
check("the one member that matches the radar gets the most weight", w[0] == max(w))
tr, fin = A.replay(forcing, params[:5], 0.5, 0.25)
check("replay keeps every member inside 0..1 saturation", all(0 <= v <= 1 for t in tr for v in t.values()) and len(fin) == 5)

# the owner's anchor (soil sample / known refill) is respected by the replay
a_day = forcing[150][0]          # inside a dry spell, so a reset is clearly visible
tr_a, fin_a = A.replay(forcing[:154], params, 0.5, 0.25, anchor=(a_day, 0.0, 0.04))
sat_after = sum(tr_a[i][forcing[151][0]] for i in range(U.N_MEMBERS)) / U.N_MEMBERS
tr_n, _ = A.replay(forcing[:154], params, 0.5, 0.25)
sat_free = sum(tr_n[i][forcing[151][0]] for i in range(U.N_MEMBERS)) / U.N_MEMBERS
check("an anchor 'soil was full on day X' resets the replay (members are ~full right after it)", sat_after > 0.6 and sat_after > sat_free + 0.15)

# ── recovery of a known truth ──
order = sorted(range(U.N_MEMBERS), key=lambda i: params[i]["taw"])
prior_mean = sum(p["taw"] for p in params) / U.N_MEMBERS
for name, j in (("small", order[0]), ("median", order[100]), ("large", order[-1])):
    rep = A.assimilate(forcing, params, radar_from(j, 0.4), end, 260, "auto")["report"]
    post = rep["taw_mm"]["posterior"][0]
    check(f"truth with {name} soil water capacity ({params[j]['taw']:.0f} mm): posterior moves toward it ({prior_mean:.0f} -> {post:.0f})",
          abs(post - params[j]["taw"]) < abs(prior_mean - params[j]["taw"]) - 3 or abs(prior_mean - params[j]["taw"]) < 8)
    check(f"   ... and it reports a smaller uncertainty than the prior", rep["taw_mm"]["posterior"][1] < rep["taw_mm"]["prior"][1])
rep = A.assimilate(forcing, params, radar_from(order[50], 0.4), end, 260, "auto")
check("a radar series that follows the model passes the unseen-pass test and becomes ACTIVE",
      rep["status"] == "active" and rep["report"]["validated"] and rep["report"]["validation"]["tests"] >= A.MIN_TESTS)
check("the unseen-pass test counts the right numbers (hits <= tests)", rep["report"]["validation"]["hits_posterior"] <= rep["report"]["validation"]["tests"])

# ── it must not hallucinate ──
r = random.Random(9)
noise = [{"date": forcing[k][0].isoformat(), "vv_db": -10 + r.gauss(0, 1), "vh_db": -16 + r.gauss(0, 1)} for k in range(0, 260, 6)]
nr = A.assimilate(forcing, params, noise, end, 260, "auto")["report"]
check("pure radar noise does not become ACTIVE (it must prove itself on unseen passes)", nr["status"] != "active")
check("pure radar noise leaves the soil estimate close to the prior",
      abs(nr["taw_mm"]["posterior"][0] - nr["taw_mm"]["prior"][0]) < 0.6 * nr["taw_mm"]["prior"][1])
few = A.assimilate(forcing, params, radar_from(order[50], 0.4)[:5], end, 260, "auto")
check("with too few passes it only collects data and changes nothing", few["status"] == "collecting" and few["weights"] is None)
check("mode 'off' switches the whole thing off", A.assimilate(forcing, params, radar_from(order[50], 0.4), end, 260, "off")["status"] == "off")
check("mode 'shadow' reports but never goes active", A.assimilate(forcing, params, radar_from(order[50], 0.4), end, 260, "shadow")["status"] == "shadow")
check("ties (changes too small to call) are skipped by the validation",
      A.rolling_validation([[0.5] * 12] * 3, [-10.0] * 12, 0)["tests"] == 0)

# ── Earth Engine side ──
rows = [{"orbit": 34, "pass": "DESCENDING"}] * 5 + [{"orbit": 107, "pass": "ASCENDING"}] * 2
check("only the orbit track seen most often is kept (same geometry, comparable values)",
      len(S.dominant_track(rows)) == 5 and S.dominant_track([]) == [])

# ── through run_daily.run ──
cfg = json.loads((ROOT / "config" / "farm_config.json").read_text())
cfg["zones"] = [{"id": 1, "name": "Z1", "area_m2": 100, "flow_lph": 2000}]
cfg["start"] = {"date": "2026-11-13", "depletion_mm": 0.0}
today = date(2026, 11, 20)
wx = {today - timedelta(days=i): {"rain": 0.0, "et0": 7.0} for i in range(7, -4, -1)}
hist = {today - timedelta(days=i): {"rain": 0.0, "et0": 5.0} for i in range(330, 6, -1)}
sar = [{"date": (today - timedelta(days=12 * k)).isoformat(), "vv_db": -10 - 0.1 * (k % 3), "vh_db": -16} for k in range(20)]
st, dec, *_ = R.run(cfg, {}, wx, {}, ({}, {}, {}, {}), today, {"weather": hist, "sar": sar})
check("decision.json carries an 'assimilation' block", "assimilation" in dec and dec["assimilation"].get("status") in ("shadow", "active", "collecting"))
_, dec0, *_ = R.run(cfg, {}, wx, {}, ({}, {}, {}, {}), today)
check("without radar data the model decides alone and says so", dec0["assimilation"]["status"] in ("off", "unavailable"))

wet_post = {"status": "active", "weights": [1.0 / 200] * 200, "final_dr": [1.0] * 200,
            "report": {"status": "active", "validated": True, "message": "test"}}
orig = R.A.assimilate
try:
    R.A.assimilate = lambda *a, **k: copy.deepcopy(wet_post)
    _, d_act, *_ = R.run(cfg, {}, wx, {}, ({}, {}, {}, {}), today, {"weather": hist, "sar": sar})
    z0 = d_act["zones"][0]
    check("ACTIVE: when radar-matched runs say the soil is wet, a 'dry' model decision is corrected", z0["decision"] == "NO_RUN" and "radar check" in z0["reason"])
    check("   ... the zone is taken out of the irrigation sequence and the change is reported", d_act["sequence"] == [] and d_act["assimilation"]["zones_changed"] == [1])
    shadow_post = dict(copy.deepcopy(wet_post), status="shadow")
    R.A.assimilate = lambda *a, **k: copy.deepcopy(shadow_post)
    _, d_sh, *_ = R.run(cfg, {}, wx, {}, ({}, {}, {}, {}), today, {"weather": hist, "sar": sar})
    check("SHADOW: the decision is untouched, but the zone shows what the radar check WOULD do",
          d_sh["zones"][0]["decision"] == dec0["zones"][0]["decision"] and d_sh["zones"][0]["uncertainty"]["shadow"]["would_decide"] == "NO_RUN")
finally:
    R.A.assimilate = orig
print(f"\n{n} checks passed (assimilation)")
