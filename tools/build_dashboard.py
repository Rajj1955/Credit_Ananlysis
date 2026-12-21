import json
import math
import pathlib
import sys

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data_mart"
TEMPLATE = pathlib.Path(__file__).resolve().parent / "dashboard_template.html"
OUT = ROOT / "docs" / "index.html"

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def read_csv(name):
    return pd.read_csv(DATA_DIR / name)


def clean_num(x):
    if pd.isna(x):
        return None
    if isinstance(x, (int,)):
        return int(x)
    if isinstance(x, float):
        if x.is_integer():
            return int(x)
        return float(x)
    return x


def records(df):
    out = []
    for row in df.to_dict(orient="records"):
        out.append({k: clean_num(v) for k, v in row.items()})
    return out


def percentile_inc(values, q):
    vals = sorted(float(v) for v in values)
    k = (len(vals) - 1) * q
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return vals[lo]
    return vals[lo] * (hi - k) + vals[hi] * (k - lo)


# ---- Read source tables (read-only) ----
am = read_csv("accounts_mart.csv")
scenarios_df = read_csv("scenarios.csv")
heatmap_clean_df = read_csv("heatmap_clean_limit_x_util.csv")
heatmap_portfolio_df = read_csv("heatmap_portfolio_limit_x_util.csv")
risk_grid_df = read_csv("risk_grid_2x3.csv")
driver_df = read_csv("driver_ranking.csv")
within_driver_df = read_csv("within_a_driver_ranking.csv")
within_coef_df = read_csv("within_a_coefficients.csv")
model_df = read_csv("model_summary.csv")
grid_df = read_csv("sensitivity_grid.csv")
one_way_df = read_csv("one_way_sensitivity.csv")
break_even_df = read_csv("break_even_assumptions.csv")
power_df = read_csv("power_mde.csv")
sample_df = read_csv("sample_size_gap.csv")
cuped_df = read_csv("cuped_proxy.csv")
be_spend_df = read_csv("break_even_incremental_spend.csv")
strata_df = read_csv("strata_sizes.csv")

assert len(am) == 30000 and am.shape[1] == 49
assert len(scenarios_df) == 9
assert len(heatmap_clean_df) == 24 and int(heatmap_clean_df.accounts.sum()) == 19570
assert len(heatmap_portfolio_df) == 24 and int(heatmap_portfolio_df.accounts.sum()) == 30000
assert len(risk_grid_df) == 6 and int(risk_grid_df.accounts.sum()) == 3818
assert len(grid_df) == 405 and len(one_way_df) == 5 and len(break_even_df) == 7
assert len(power_df) == 12 and len(sample_df) == 4 and len(cuped_df) == 2
assert len(strata_df) == 6 and len(be_spend_df) == 2

# ---- Account-level counts only (aggregated; never embed the 30,000 rows) ----
portfolio = {
    "accounts": int(len(am)),
    "defaultRatePct": round(float(am.default_flag.mean()) * 100, 1),
    "avgLimitNtd": int(round(float(am.LIMIT_BAL.mean()))),
    "avgUtilizationPct": round(float(am.avg_utilization.mean()) * 100, 1),
}
assert portfolio == {"accounts": 30000, "defaultRatePct": 22.1, "avgLimitNtd": 167484, "avgUtilizationPct": 37.3}

activity_order = ["Dormant", "Newly active", "Lapsed", "Active"]
activity = []
for short in activity_order:
    g = am[am.activity_short == short]
    activity.append({
        "short": short,
        "status": str(g.activity_status.iloc[0]),
        "accounts": int(len(g)),
        "sharePct": round(len(g) / len(am) * 100, 1),
        "defaultRatePct": round(float(g.default_flag.mean()) * 100, 1),
        "avgLimitNtd": int(round(float(g.LIMIT_BAL.mean()))),
    })
assert [a["accounts"] for a in activity] == [966, 1460, 466, 27108]
assert [a["sharePct"] for a in activity] == [3.2, 4.9, 1.6, 90.4]
assert [a["defaultRatePct"] for a in activity] == [35.9, 21.0, 19.7, 21.7]
assert [a["avgLimitNtd"] for a in activity] == [211418, 165938, 205172, 165354]

dormant_split = []
for code, label in [("X1", "Dormant - no consumption (PAY_0 = -2)"), ("X2", "Dormant - delinquent (PAY_0 > 0)")]:
    g = am[am.priority_group_code == code]
    dormant_split.append({
        "code": code,
        "label": label,
        "accounts": int(len(g)),
        "defaultRatePct": round(float(g.default_flag.mean()) * 100, 1),
        "avgLimitNtd": int(round(float(g.LIMIT_BAL.mean()))),
    })
assert [d["accounts"] for d in dormant_split] == [361, 605]
assert [d["defaultRatePct"] for d in dormant_split] == [32.7, 37.9]

non_dormant = am[am.activity_short != "Dormant"]
assert len(non_dormant) == 29034
clean_vs_stressed = []
for util_key, short_label in [("1 low (<10%)", "Low (<10%)"), ("2 mid (10-30%)", "Mid (10-30%)"), ("3 high (30%+)", "High (30%+)")]:
    entry = {"group": short_label}
    for rp_key, rp_name in [("Clean (no delay)", "clean"), ("Stressed (any delay)", "stressed")]:
        g = non_dormant[(non_dormant.util_group == util_key) & (non_dormant.repayment_profile == rp_key)]
        entry[rp_name] = {
            "accounts": int(len(g)),
            "shareNonDormantPct": round(len(g) / len(non_dormant) * 100, 1),
            "defaultRatePct": round(float(g.default_flag.mean()) * 100, 1),
        }
    clean_vs_stressed.append(entry)
assert [c["clean"]["accounts"] for c in clean_vs_stressed] == [7433, 3150, 8987]
assert [c["stressed"]["accounts"] for c in clean_vs_stressed] == [2635, 1074, 5755]
assert [c["clean"]["defaultRatePct"] for c in clean_vs_stressed] == [12.2, 7.1, 12.0]
assert [c["stressed"]["defaultRatePct"] for c in clean_vs_stressed] == [31.0, 40.2, 49.1]

clean_low = non_dormant[(non_dormant.util_group == "1 low (<10%)") & (non_dormant.repayment_profile == "Clean (no delay)")]
stressed_low = non_dormant[(non_dormant.util_group == "1 low (<10%)") & (non_dormant.repayment_profile == "Stressed (any delay)")]
clean_low_util = {
    "accounts": int(len(clean_low)),
    "defaultRatePct": round(float(clean_low.default_flag.mean()) * 100, 1),
    "shareNonDormantPct": round(len(clean_low) / len(non_dormant) * 100, 1),
    "stressedAccounts": int(len(stressed_low)),
    "stressedDefaultRatePct": round(float(stressed_low.default_flag.mean()) * 100, 1),
}
assert clean_low_util == {"accounts": 7433, "defaultRatePct": 12.2, "shareNonDormantPct": 25.6, "stressedAccounts": 2635, "stressedDefaultRatePct": 31.0}

# ---- Segment cards (from accounts_mart aggregates, verified against outputs) ----
priority_a_g = am[am.priority_group_code == "A"]
phase1_g = am[am.is_phase1_300k == 1]
sub150_g = am[(am.priority_group_code == "A") & (am.LIMIT_BAL < 300000)]

priority_a = {
    "accounts": int(len(priority_a_g)),
    "sharePortfolioPct": round(len(priority_a_g) / len(am) * 100, 1),
    "defaultRatePct": round(float(priority_a_g.default_flag.mean()) * 100, 1),
    "avgUtilizationPct": round(float(priority_a_g.avg_utilization.mean()) * 100, 1),
    "avgUnusedHeadroomNtd": int(round(float(priority_a_g.unused_headroom_ntd.mean()))),
    "avgLimitNtd": int(round(float(priority_a_g.LIMIT_BAL.mean()))),
    "avgMonthlyBillNtd": int(round(float(priority_a_g.avg_monthly_bill_ntd.mean()))),
    "totalUnusedHeadroomNtd": int(round(float(priority_a_g.unused_headroom_ntd.sum()))),
    "defaultEvents": int(priority_a_g.default_flag.sum()),
}
assert priority_a == {
    "accounts": 3818, "sharePortfolioPct": 12.7, "defaultRatePct": 8.5, "avgUtilizationPct": 4.0,
    "avgUnusedHeadroomNtd": 274539, "avgLimitNtd": 286173, "avgMonthlyBillNtd": 11634,
    "totalUnusedHeadroomNtd": 1048190626, "defaultEvents": 326,
}

phase1 = {
    "accounts": int(len(phase1_g)),
    "sharePortfolioPct": round(len(phase1_g) / len(am) * 100, 1),
    "defaultRatePct": round(float(phase1_g.default_flag.mean()) * 100, 1),
    "avgUtilizationPct": round(float(phase1_g.avg_utilization.mean()) * 100, 1),
    "avgUnusedHeadroomNtd": int(round(float(phase1_g.unused_headroom_ntd.mean()))),
    "avgLimitNtd": int(round(float(phase1_g.LIMIT_BAL.mean()))),
    "avgMonthlyBillNtd": int(round(float(phase1_g.avg_monthly_bill_ntd.mean()))),
    "totalUnusedHeadroomNtd": int(round(float(phase1_g.unused_headroom_ntd.sum()))),
    "defaultEvents": int(phase1_g.default_flag.sum()),
}
assert phase1 == {
    "accounts": 1538, "sharePortfolioPct": 5.1, "defaultRatePct": 6.8, "avgUtilizationPct": 4.1,
    "avgUnusedHeadroomNtd": 383019, "avgLimitNtd": 399662, "avgMonthlyBillNtd": 16643,
    "totalUnusedHeadroomNtd": 589083668, "defaultEvents": 104,
}

sub150 = {
    "accounts": int(len(sub150_g)),
    "sharePortfolioPct": round(len(sub150_g) / len(am) * 100, 1),
    "defaultRatePct": round(float(sub150_g.default_flag.mean()) * 100, 1),
    "avgUtilizationPct": round(float(sub150_g.avg_utilization.mean()) * 100, 1),
    "avgUnusedHeadroomNtd": int(round(float(sub150_g.unused_headroom_ntd.mean()))),
    "avgLimitNtd": int(round(float(sub150_g.LIMIT_BAL.mean()))),
    "avgMonthlyBillNtd": int(round(float(sub150_g.avg_monthly_bill_ntd.mean()))),
    "totalUnusedHeadroomNtd": int(round(float(sub150_g.unused_headroom_ntd.sum()))),
    "defaultEvents": int(sub150_g.default_flag.sum()),
}
assert sub150 == {
    "accounts": 2280, "sharePortfolioPct": 7.6, "defaultRatePct": 9.7, "avgUtilizationPct": 3.9,
    "avgUnusedHeadroomNtd": 201363, "avgLimitNtd": 209618, "avgMonthlyBillNtd": 8256,
    "totalUnusedHeadroomNtd": 459106958, "defaultEvents": 222,
}


def target_profile(g):
    return {
        "accounts": int(len(g)),
        "defaultRate": float(g.default_flag.mean()),
        "avgUnusedHeadroomNtd": float(g.unused_headroom_ntd.mean()),
        "avgUtilization": float(g.avg_utilization.mean()),
        "avgLimitNtd": float(g.LIMIT_BAL.mean()),
        "avgMonthlyBillNtd": float(g.avg_monthly_bill_ntd.mean()),
        "totalUnusedHeadroomNtd": float(g.unused_headroom_ntd.sum()),
    }


target_options = ["Priority A - full", "Priority A - 300K+ phase 1", "Priority A - 150K-300K"]
target_profiles = {
    "Priority A - full": target_profile(priority_a_g),
    "Priority A - 300K+ phase 1": target_profile(phase1_g),
    "Priority A - 150K-300K": target_profile(sub150_g),
}

what_if_defaults = {"activation": 0.15, "conversion": 0.015, "yield": 0.02, "lgd": 0.5, "cost": 25}


def compute_what_if(target_key, params):
    t = target_profiles[target_key]
    responders = t["accounts"] * params["activation"]
    monthly_spend_per_responder = t["avgUnusedHeadroomNtd"] * params["conversion"]
    monthly_incremental = responders * monthly_spend_per_responder
    revenue = monthly_incremental * 6 * params["yield"]
    loss = monthly_incremental * t["defaultRate"] * params["lgd"]
    cost = t["accounts"] * params["cost"]
    net = revenue - loss - cost
    return {
        "responders": responders,
        "monthlySpendPerResponder": monthly_spend_per_responder,
        "monthlyIncremental": monthly_incremental,
        "revenue": revenue,
        "loss": loss,
        "cost": cost,
        "net": net,
        "netPerTargeted": net / t["accounts"],
    }


expected_what_if = {
    "Priority A - full": {"net": 86874, "netPerTargeted": 23, "responders": 572.7, "monthlyIncremental": 2358429, "revenue": 283011, "loss": 100687, "cost": 95450},
    "Priority A - 300K+ phase 1": {"net": 75789, "netPerTargeted": 49, "responders": 230.7, "monthlyIncremental": 1325438, "revenue": 159053, "loss": 44813, "cost": 38450},
    "Priority A - 150K-300K": {"net": 16669, "netPerTargeted": 7, "responders": 342.0, "monthlyIncremental": 1032991, "revenue": 123959, "loss": 50290, "cost": 57000},
}
for key, exp in expected_what_if.items():
    got = compute_what_if(key, what_if_defaults)
    assert round(got["net"]) == exp["net"], (key, got["net"], exp["net"])
    assert round(got["netPerTargeted"]) == exp["netPerTargeted"], (key, got["netPerTargeted"])
    assert round(got["responders"], 1) == exp["responders"], (key, got["responders"])
    assert round(got["monthlyIncremental"]) == exp["monthlyIncremental"], (key, got["monthlyIncremental"])
    assert round(got["revenue"]) == exp["revenue"], (key, got["revenue"])
    assert round(got["loss"]) == exp["loss"], (key, got["loss"])
    assert round(got["cost"]) == exp["cost"], (key, got["cost"])

# Scenario base rows must match the what-if arithmetic at defaults.
for key in target_options:
    base_row = scenarios_df[(scenarios_df.target_group == key) & (scenarios_df.scenario == "Base")].iloc[0]
    assert round(float(base_row.net_contribution_ntd)) == expected_what_if[key]["net"]

# ---- Grid summary ----
grid_vals = [float(v) for v in grid_df.net_contribution_ntd.tolist()]
grid_positive = int((grid_df.profitable == 1).sum())
grid_summary = {
    "scenarios": int(len(grid_df)),
    "positiveCount": grid_positive,
    "positiveSharePct": round(grid_positive / len(grid_df) * 100, 1),
    "medianNet": int(round(percentile_inc(grid_vals, 0.5))),
    "p5Net": int(round(percentile_inc(grid_vals, 0.05))),
    "p95Net": int(round(percentile_inc(grid_vals, 0.95))),
    "worstNet": int(round(min(grid_vals))),
    "bestNet": int(round(max(grid_vals))),
}
assert grid_summary == {
    "scenarios": 405, "positiveCount": 263, "positiveSharePct": 64.9,
    "medianNet": 52199, "p5Net": -163833, "p95Net": 453972,
    "worstNet": -190779, "bestNet": 809122,
}

# Compact 405-row grid: [activationPct, conversionPctMonthly, yieldPct, lgdPct, costNtd, monthlyIncremental, net, netPerTargeted, profitable]
grid_rows = []
for row in grid_df.itertuples(index=False):
    grid_rows.append([
        clean_num(row.activation_rate_pct),
        clean_num(row.headroom_conversion_pct_monthly),
        clean_num(row.revenue_yield_pct),
        clean_num(row.lgd_pct),
        clean_num(row.cost_per_targeted_ntd),
        clean_num(row.monthly_incremental_spend_ntd),
        clean_num(row.net_contribution_ntd),
        clean_num(row.net_per_targeted_account_ntd),
        int(row.profitable),
    ])

data = {
    "portfolio": portfolio,
    "activity": activity,
    "dormantSplit": dormant_split,
    "cleanVsStressed": clean_vs_stressed,
    "cleanLowUtil": clean_low_util,
    "priorityA": priority_a,
    "phase1": phase1,
    "sub150": sub150,
    "targetOptions": target_options,
    "targetProfiles": target_profiles,
    "whatIfDefaults": what_if_defaults,
    "scenarios": records(scenarios_df),
    "heatmapClean": records(heatmap_clean_df),
    "heatmapPortfolio": records(heatmap_portfolio_df),
    "riskGrid": records(risk_grid_df),
    "driverRanking": records(driver_df),
    "withinADriverRanking": records(within_driver_df),
    "withinACoefficients": records(within_coef_df),
    "modelSummary": records(model_df),
    "sensitivityGrid": grid_rows,
    "gridSummary": grid_summary,
    "oneWaySensitivity": records(one_way_df),
    "breakEvenAssumptions": records(break_even_df),
    "powerMde": records(power_df),
    "sampleSizeGap": records(sample_df),
    "cupedProxy": records(cuped_df),
    "breakEvenIncrementalSpend": records(be_spend_df),
    "strataSizes": records(strata_df),
}

data_json = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
data_json = data_json.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")

template = TEMPLATE.read_text(encoding="utf-8")
if "__DATA_JSON__" not in template:
    raise SystemExit("Template placeholder missing")
html = template.replace("__DATA_JSON__", data_json)
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(html, encoding="utf-8", newline="\n")

print("DATA ASSERTIONS PASSED")
print("what-if Base nets:", {k: round(compute_what_if(k, what_if_defaults)["net"], 2) for k in target_options})
print("grid summary:", grid_summary)
print("wrote:", OUT, "bytes:", OUT.stat().st_size)
