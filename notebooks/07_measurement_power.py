"""Step 5a: measurement-frame and power / MDE inputs for the phase-1 pilot.

This is a *design* calculation on the UCI proxy, not a finding about any live portfolio.
It answers: if we ran an account-level holdout in Priority A, how much
incremental spend per targeted account could we detect, and is phase 1
powered to confirm the illustrative Base case?

Outputs
-------
- outputs/05_phase1_strata.csv
- outputs/05_power_mde.csv
- outputs/05_sample_size_gap.csv
- outputs/05_break_even_incremental_spend.csv
- outputs/05_cuped_proxy.csv
- outputs/05_step5_measurement_summary.txt
"""
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DB = ROOT / "credit_activation.duckdb"

ALPHA = 0.05
POWER = 0.80
Z_ALPHA = stats.norm.ppf(1 - ALPHA / 2)
Z_BETA = stats.norm.ppf(POWER)
BASE_ACTIVATION = 0.15
BASE_CONVERSION = 0.015
BASE_YIELD = 0.02
BASE_LGD = 0.50
BASE_COST = 25.0
HORIZON = 6
DEFAULT_RATE_A = 0.0854
DEFAULT_RATE_A300 = 0.0676


def mde(sd: float, n: int, alloc: float) -> float:
    """Two-sided 5% / 80% power MDE for a difference in means (ITT)."""
    n_t = n * alloc
    n_c = n * (1 - alloc)
    return (Z_ALPHA + Z_BETA) * sd * np.sqrt(1 / n_t + 1 / n_c)


def power_at(delta: float, sd: float, n: int, alloc: float) -> float:
    se = sd * np.sqrt(1 / (n * alloc) + 1 / (n * (1 - alloc)))
    ncp = abs(delta) / se
    return float(stats.norm.cdf(ncp - Z_ALPHA) + stats.norm.cdf(-ncp - Z_ALPHA))


def required_n(delta: float, sd: float, alloc: float = 0.50) -> float:
    """Total n needed for 80% power at a given effect (two-sided 5%)."""
    # (z_a + z_b)^2 * sd^2 * (1/alloc + 1/(1-alloc)) / delta^2
    return float((Z_ALPHA + Z_BETA) ** 2 * sd ** 2 * (1 / alloc + 1 / (1 - alloc)) / delta ** 2)


con = duckdb.connect(str(DB), read_only=True)
df = con.execute("SELECT * FROM v_credit_base").fetchdf()
con.close()

df["stressed"] = (df[["PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6"]].max(axis=1) > 0).astype(int)
for i in range(1, 7):
    df[f"b{i}"] = df[f"BILL_AMT{i}"].clip(lower=0)

df["avg_bill_calc"] = df[[f"b{i}" for i in range(1, 7)]].mean(axis=1)
df["util_calc"] = df["avg_bill_calc"] / df["LIMIT_BAL"]
df["is_priority_a"] = (
    (df["stressed"] == 0)
    & (~df["activity_status"].str.startswith("1 Dormant"))
    & (df["util_calc"] >= 0.01)
    & (df["util_calc"] <= 0.10)
    & (df["LIMIT_BAL"] >= 150_000)
)
df["is_a300"] = df["is_priority_a"] & (df["LIMIT_BAL"] >= 300_000)

df["spend90_post"] = df[["b1", "b2", "b3"]].sum(axis=1)
df["spend90_pre"] = df[["b4", "b5", "b6"]].sum(axis=1)
df["spend180"] = df[["b1", "b2", "b3", "b4", "b5", "b6"]].sum(axis=1)

# Pre-period utilisation (Apr-Jun) for CUPED illustration and strata.
df["util90_pre"] = df[["b4", "b5", "b6"]].mean(axis=1) / df["LIMIT_BAL"]
df["headroom"] = df["LIMIT_BAL"] - df["avg_bill_calc"]

TARGETS = [
    ("Priority A - 300K+ (phase 1)", df["is_a300"], 383_019.0, DEFAULT_RATE_A300),
    ("Priority A - full", df["is_priority_a"], 274_539.0, DEFAULT_RATE_A),
]

# ---------------------------------------------------------------------------
# 1) Phase-1 strata (6 cells: utilisation sub-band x pre-period spend half)
# ---------------------------------------------------------------------------
a300 = df[df["is_a300"]].copy()
a300["util_sub"] = pd.cut(
    a300["util_calc"],
    bins=[0.01, 0.03, 0.05, 0.10],
    labels=["1-3%", "3-5%", "5-10%"],
    include_lowest=True,
    right=True,
)
a300["pre_spend_half"] = pd.qcut(a300["spend90_pre"], q=2, labels=["Below median", "Above median"])
strata = (
    a300.groupby(["util_sub", "pre_spend_half"], observed=True)
    .agg(
        accounts=("customer_id", "count"),
        default_events=("default_flag", "sum"),
        default_rate_pct=("default_flag", lambda s: round(s.mean() * 100, 1)),
        avg_limit_ntd=("LIMIT_BAL", "mean"),
        avg_headroom_ntd=("headroom", "mean"),
        avg_pre90_spend_ntd=("spend90_pre", "mean"),
    )
    .reset_index()
)
strata["util_sub"] = strata["util_sub"].astype(str)
strata["pre_spend_half"] = strata["pre_spend_half"].astype(str)
for c in ["avg_limit_ntd", "avg_headroom_ntd", "avg_pre90_spend_ntd"]:
    strata[c] = strata[c].round(0).astype(int)
strata.to_csv(OUT / "05_phase1_strata.csv", index=False)

# ---------------------------------------------------------------------------
# 2) Power / MDE by target, horizon and allocation
# ---------------------------------------------------------------------------
power_rows = []
sample_rows = []
cuped_rows = []

for name, mask, avg_headroom, default_rate in TARGETS:
    d = df[mask].copy()
    n = len(d)
    base_monthly = BASE_ACTIVATION * BASE_CONVERSION * avg_headroom
    base_effect = {90: base_monthly * 3, 180: base_monthly * 6}

    winsor = {}
    for horizon, col in [(90, "spend90_post"), (180, "spend180")]:
        cap = d[col].quantile(0.99)
        w = d[col].clip(upper=cap)
        winsor[horizon] = (col, cap, w)

    for horizon, (col, cap, w) in winsor.items():
        sd_raw = float(d[col].std(ddof=1))
        sd_w = float(w.std(ddof=1))
        for alloc in (0.50, 0.70, 0.80):
            m = mde(sd_w, n, alloc)
            p = power_at(base_effect[horizon], sd_w, n, alloc)
            power_rows.append({
                "target_group": name,
                "horizon_days": horizon,
                "accounts": n,
                "allocation_to_treatment": alloc,
                "holdout_share": round(1 - alloc, 2),
                "winsor_cap_ntd": round(cap, 0),
                "sd_raw_ntd": round(sd_raw, 0),
                "sd_winsor99_ntd": round(sd_w, 0),
                "mde_ntd": round(m, 0),
                "base_incremental_ntd": round(base_effect[horizon], 0),
                "mde_over_base": round(m / base_effect[horizon], 2),
                "power_at_base_pct": round(p * 100, 1),
            })

        req = required_n(base_effect[horizon], sd_w, 0.50)
        sample_rows.append({
            "target_group": name,
            "horizon_days": horizon,
            "base_incremental_ntd": round(base_effect[horizon], 0),
            "sd_winsor99_ntd": round(sd_w, 0),
            "required_total_n_50_50": int(np.ceil(req)),
            "available_n": n,
            "shortfall_n": int(np.ceil(req)) - n,
            "shortfall_pct": round((np.ceil(req) - n) / n * 100, 0),
            "power_at_base_50_50_pct": round(power_at(base_effect[horizon], sd_w, n, 0.50) * 100, 1),
        })

    # CUPED illustration on 90-day post-period spend, using the prior 90-day
    # proxy window (Apr-Jun) as the pre-period covariate.
    cap90 = d["spend90_post"].quantile(0.99)
    y = d["spend90_post"].clip(upper=cap90)
    x = d["spend90_pre"]
    slope, intercept, r, _, _ = stats.linregress(x, y)
    resid = y - (intercept + slope * x)
    var_reduction = 1 - resid.var(ddof=1) / y.var(ddof=1)
    cuped_rows.append({
        "target_group": name,
        "accounts": n,
        "pre_post_corr": round(r, 3),
        "r_squared": round(r ** 2, 3),
        "variance_reduction_pct": round(var_reduction * 100, 1),
        "residual_sd_ntd": round(resid.std(ddof=1), 0),
        "unadjusted_mde_50_50_ntd": round(mde(y.std(ddof=1), n, 0.50), 0),
        "cuped_mde_50_50_ntd": round(mde(resid.std(ddof=1), n, 0.50), 0),
        "cuped_mde_80_20_ntd": round(mde(resid.std(ddof=1), n, 0.80), 0),
    })

power_df = pd.DataFrame(power_rows)
sample_df = pd.DataFrame(sample_rows)
cuped_df = pd.DataFrame(cuped_rows)
power_df.to_csv(OUT / "05_power_mde.csv", index=False)
sample_df.to_csv(OUT / "05_sample_size_gap.csv", index=False)
cuped_df.to_csv(OUT / "05_cuped_proxy.csv", index=False)

# ---------------------------------------------------------------------------
# 3) Break-even incremental spend per targeted account (6-month horizon)
# ---------------------------------------------------------------------------
be_rows = []
for name, _, avg_headroom, default_rate in TARGETS:
    # net = m_monthly * (horizon*yield - PD*LGD) - cost  (loss proxy uses one month's spend)
    contribution_per_nt_monthly = HORIZON * BASE_YIELD - default_rate * BASE_LGD
    be_monthly = BASE_COST / contribution_per_nt_monthly
    be_6m = be_monthly * HORIZON
    base_monthly = BASE_ACTIVATION * BASE_CONVERSION * avg_headroom
    be_activation = be_monthly / (avg_headroom * BASE_CONVERSION)
    be_rows.append({
        "target_group": name,
        "avg_headroom_ntd": avg_headroom,
        "default_rate_pct": round(default_rate * 100, 2),
        "base_monthly_incremental_per_targeted_ntd": round(base_monthly, 0),
        "base_90d_incremental_per_targeted_ntd": round(base_monthly * 3, 0),
        "base_180d_incremental_per_targeted_ntd": round(base_monthly * 6, 0),
        "break_even_monthly_incremental_per_targeted_ntd": round(be_monthly, 0),
        "break_even_180d_incremental_per_targeted_ntd": round(be_6m, 0),
        "break_even_activation_pct_at_base_conversion": round(be_activation * 100, 1),
    })
be_df = pd.DataFrame(be_rows)
be_df.to_csv(OUT / "05_break_even_incremental_spend.csv", index=False)

# ---------------------------------------------------------------------------
# Summary log
# ---------------------------------------------------------------------------
lines = []
lines.append("STEP 5 MEASUREMENT POWER / MDE INPUTS")
lines.append("=" * 60)
lines.append("Proxy: UCI Default of Credit Card Clients (Taiwan, 2005). Design math only; public proxy data, not company data.")
lines.append(f"Two-sided alpha {ALPHA:.2f}; power {POWER:.0%}; outcomes winsorized at the 99th percentile within target.")
lines.append("Spend = sum of positive statement bills (BILL_AMT) over 90 or 180 days. Not transaction spend.")
lines.append("")
lines.append("Phase-1 experiment frame: Priority A 300K+ (clean, non-dormant, 1-10% util, limit >= NT$300K)")
lines.append(f"Accounts: {len(a300):,}; defaults: {int(a300['default_flag'].sum()):,} ({a300['default_flag'].mean()*100:.2f}%)")
lines.append(f"Avg unused headroom: NT${a300['headroom'].mean():,.0f}")
lines.append("Strata: utilisation sub-band (1-3 / 3-5 / 5-10%) x pre-period 90-day spend half (6 cells).")
lines.append("")
lines.append("POWER / MDE")
lines.append(power_df.to_string(index=False))
lines.append("")
lines.append("SAMPLE SIZE AT BASE EFFECT")
lines.append(sample_df.to_string(index=False))
lines.append("")
lines.append("BREAK-EVEN INCREMENTAL SPEND PER TARGETED ACCOUNT (6m horizon, other Base inputs held)")
lines.append(be_df.to_string(index=False))
lines.append("")
lines.append("CUPED ILLUSTRATION (90d post vs prior 90d proxy window; not a real pre-period)")
lines.append(cuped_df.to_string(index=False))
lines.append("")
lines.append("Read-out: phase 1 is a directional learning pilot, not a confirmatory test. With 1,538 accounts at 50/50,")
lines.append("180-day MDE is about NT$9.3K vs a Base incremental spend of about NT$5.2K (~35% power).")

log_text = "\n".join(lines) + "\n"
(OUT / "05_step5_measurement_summary.txt").write_text(log_text, encoding="utf-8")
print(log_text)
