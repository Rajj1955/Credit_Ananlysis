"""Step 3: interpretable driver models + illustrative opportunity sizing.

Outputs
-------
- outputs/04_01..04_06_*.csv  : descriptive SQL driver profiles (sql/04_driver_profiles.sql)
- outputs/04_07_models_summary.csv
- outputs/04_08_priority_a_driver_coefficients.csv
- outputs/04_09_priority_a_driver_ranking.csv
- outputs/04_10_priority_a_default_coefficients.csv
- outputs/04_11_priority_a_default_ranking.csv
- outputs/04_12_opportunity_scenarios.csv
- outputs/04_13_sensitivity_grid_priority_a.csv
- outputs/04_14_one_way_sensitivity.csv
- outputs/04_15_break_even.csv
- outputs/04_step3_summary.txt

Important: models are descriptive, not causal. Sizing is an illustrative NT$ exercise,
not a revenue forecast or an internal P&L claim.
"""
from pathlib import Path
import re
import warnings

import duckdb
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
DB = ROOT / "credit_activation.duckdb"

HORIZON_MONTHS = 6
BASE_COST_NTD = 25

# Scenario values for the illustrative sizing model.
SCENARIOS = {
    "Downside": dict(activation_rate=0.10, headroom_conversion=0.005, revenue_yield=0.01,
                      lgd=0.70, cost_per_targeted=50),
    "Base": dict(activation_rate=0.15, headroom_conversion=0.015, revenue_yield=0.02,
                  lgd=0.50, cost_per_targeted=BASE_COST_NTD),
    "Upside": dict(activation_rate=0.20, headroom_conversion=0.025, revenue_yield=0.03,
                    lgd=0.30, cost_per_targeted=0),
}

# Source: SQL file queries.
QUERY_PATTERN = re.compile(r"(?m)^-- @query:\s*(\S+)\s*$")


def parse_queries(sql_text: str) -> dict[str, str]:
    parts = QUERY_PATTERN.split(sql_text)
    queries: dict[str, str] = {}
    for i in range(1, len(parts), 2):
        queries[parts[i].strip()] = parts[i + 1].strip()
    return queries


def run_sql_queries(con: duckdb.DuckDBPyConnection, sql_text: str, prefix: str, log_lines: list[str]):
    """Execute named queries, export CSVs, return {name: DataFrame}."""
    results: dict[str, pd.DataFrame] = {}
    for name, query in parse_queries(sql_text).items():
        df = con.execute(query).fetchdf()
        results[name] = df
        csv_path = OUT / f"{prefix}_{name}.csv"
        df.to_csv(csv_path, index=False)
        block = f"=== {prefix}_{name} ===\n{df.to_string(index=False)}\n"
        print(block)
        log_lines.append(block)
        log_lines.append(f"Saved: {csv_path}\n")
    return results


def cv_auc(data: pd.DataFrame, target: str, formula: str, seed: int = 42) -> float:
    """5-fold stratified CV AUC for a statsmodels logit formula."""
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=seed)
    preds = pd.Series(index=data.index, dtype=float)
    for train_idx, test_idx in skf.split(data, data[target]):
        fit = smf.logit(formula, data=data.iloc[train_idx]).fit(disp=0, maxiter=200)
        preds.iloc[test_idx] = fit.predict(data.iloc[test_idx])
    return float(roc_auc_score(data[target], preds))


def pretty_term(term: str) -> str:
    labels = {
        "limit_300kplus": "Limit >= NT$300K (vs 150K-300K)",
        "age10": "Age (per 10 years)",
        "male": "Male (vs female)",
        "uniplus": "University+ (vs below/unknown)",
        "married": "Married (vs single/other)",
        "positive_bill_months": "Positive-bill months (0-6)",
        "no_cons_months": "No-consumption months (PAY=-2, 0-6)",
        "revolving_months": "Revolving months (PAY=0, 0-6)",
        "C(util_sub, Treatment('5-10%'))[T.1-3%]": "Utilization 1-3% (vs 5-10%)",
        "C(util_sub, Treatment('5-10%'))[T.3-5%]": "Utilization 3-5% (vs 5-10%)",
    }
    if term in labels:
        return labels[term]
    if "util_sub" in term and "[T.1-3%]" in term:
        return "Utilization 1-3% (vs 5-10%)"
    if "util_sub" in term and "[T.3-5%]" in term:
        return "Utilization 3-5% (vs 5-10%)"
    return term


def fit_binary_logit(data: pd.DataFrame, formula: str, target: str, model_name: str,
                     driver_terms: list[tuple[str, str]], notes: str):
    """Fit logit, build coefficient table, drop-one LR driver ranking and model stats."""
    fit = smf.logit(formula, data=data).fit(disp=0, maxiter=200)

    coef_rows = []
    for term in fit.params.index:
        if term == "Intercept":
            continue
        or_value = float(np.exp(fit.params[term]))
        ci = fit.conf_int().loc[term]
        coef_rows.append({
            "term": term,
            "variable": pretty_term(term),
            "odds_ratio": or_value,
            "ci_low": float(np.exp(ci.iloc[0])),
            "ci_high": float(np.exp(ci.iloc[1])),
            "p_value": float(fit.pvalues[term]),
            "direction": "Higher odds" if or_value > 1 else "Lower odds",
        })
    coef_df = pd.DataFrame(coef_rows).sort_values("odds_ratio", ascending=False)

    # Drop-one likelihood-ratio tests: how much does each driver contribute?
    rhs_terms = formula.split(" ~ ", 1)[1].split(" + ")
    rank_rows = []
    for driver, formula_term in driver_terms:
        reduced_formula = f"{target} ~ " + " + ".join(t for t in rhs_terms if t != formula_term)
        reduced = smf.logit(reduced_formula, data=data).fit(disp=0, maxiter=200)
        lr_chi2 = float(2 * (fit.llf - reduced.llf))
        df_diff = int(round(fit.df_model - reduced.df_model))
        p_value = float(stats.chi2.sf(lr_chi2, df_diff))

        # Human-readable effect summary from the full model.
        if formula_term.startswith("C("):
            related = coef_df[coef_df["term"].str.startswith("C(")]
            effect = "; ".join(
                f"{pretty_term(r.term).split(' (')[0]}: OR {r.odds_ratio:.2f}"
                for r in related.itertuples()
            )
        else:
            row = coef_df[coef_df["term"] == formula_term]
            effect = f"OR {row['odds_ratio'].iloc[0]:.2f}" if not row.empty else ""

        rank_rows.append({
            "driver": driver,
            "variable": pretty_term(formula_term.split("[")[0]) if formula_term.startswith("C(") else pretty_term(formula_term),
            "lr_chi2": lr_chi2,
            "df": df_diff,
            "p_value": p_value,
            "effect_summary": effect,
        })
    rank_df = pd.DataFrame(rank_rows).sort_values("lr_chi2", ascending=False).reset_index(drop=True)
    rank_df.insert(0, "rank", np.arange(1, len(rank_df) + 1))

    in_sample_auc = float(roc_auc_score(data[target], fit.predict(data)))
    cv_auc_value = cv_auc(data, target, formula)
    stats_row = {
        "model": model_name,
        "target": target,
        "n": int(fit.nobs),
        "events": int(data[target].sum()),
        "event_share_pct": round(float(data[target].mean()) * 100, 2),
        "pseudo_r2_mcfadden": round(float(fit.prsquared), 4),
        "aic": round(float(fit.aic), 1),
        "auc_in_sample": round(in_sample_auc, 3),
        "auc_5fold_cv": round(cv_auc_value, 3),
        "notes": notes,
    }
    return fit, coef_df, rank_df, stats_row


def size_target(inputs: dict, activation_rate: float, headroom_conversion: float,
                revenue_yield: float, lgd: float, cost_per_targeted: float,
                horizon_months: int = HORIZON_MONTHS) -> dict:
    """Illustrative six-month sizing arithmetic; all amounts in nominal NT$."""
    accounts = inputs["accounts"]
    responders = accounts * activation_rate
    monthly_spend_per_responder = inputs["avg_headroom"] * headroom_conversion
    monthly_incremental_spend = responders * monthly_spend_per_responder
    revenue_before_loss = monthly_incremental_spend * horizon_months * revenue_yield
    # One-period incremental exposure proxy: one month of incremental spend x PD x LGD.
    loss_proxy = monthly_incremental_spend * inputs["default_rate"] * lgd
    campaign_cost = accounts * cost_per_targeted
    net_contribution = revenue_before_loss - loss_proxy - campaign_cost
    return {
        "responders": responders,
        "monthly_incremental_spend_per_responder_ntd": monthly_spend_per_responder,
        "monthly_incremental_spend_ntd": monthly_incremental_spend,
        "revenue_before_credit_loss_ntd": revenue_before_loss,
        "incremental_loss_proxy_ntd": loss_proxy,
        "campaign_cost_ntd": campaign_cost,
        "net_contribution_ntd": net_contribution,
        "net_per_targeted_account_ntd": net_contribution / accounts if accounts else np.nan,
    }


# ---------------------------------------------------------------------------
# 1) Descriptive SQL profiles
# ---------------------------------------------------------------------------
con = duckdb.connect(str(DB))
con.execute((ROOT / "sql" / "01_base_view.sql").read_text(encoding="utf-8"))
print("Base view refreshed. Rows:", con.execute("SELECT COUNT(*) FROM v_credit_base").fetchone()[0])

log_lines: list[str] = []
sql04 = (ROOT / "sql" / "04_driver_profiles.sql").read_text(encoding="utf-8")
sql04_results = run_sql_queries(con, sql04, "04", log_lines)

# ---------------------------------------------------------------------------
# 2) Analytic extract + derived flags for modelling
# ---------------------------------------------------------------------------
df = con.execute("""
SELECT
  *,
  CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed,
  ((PAY_0 = -2)::INT + (PAY_2 = -2)::INT + (PAY_3 = -2)::INT
   + (PAY_4 = -2)::INT + (PAY_5 = -2)::INT + (PAY_6 = -2)::INT) AS no_cons_months,
  ((PAY_0 = 0)::INT + (PAY_2 = 0)::INT + (PAY_3 = 0)::INT
   + (PAY_4 = 0)::INT + (PAY_5 = 0)::INT + (PAY_6 = 0)::INT) AS revolving_months,
  ((PAY_0 = -1)::INT + (PAY_2 = -1)::INT + (PAY_3 = -1)::INT
   + (PAY_4 = -1)::INT + (PAY_5 = -1)::INT + (PAY_6 = -1)::INT) AS paid_duly_months,
  (GREATEST(BILL_AMT1, 0) + GREATEST(BILL_AMT2, 0) + GREATEST(BILL_AMT3, 0)
   + GREATEST(BILL_AMT4, 0) + GREATEST(BILL_AMT5, 0) + GREATEST(BILL_AMT6, 0)) / 6.0 AS avg_monthly_bill_ntd,
  LIMIT_BAL * (1 - avg_utilization) AS unused_headroom_ntd
FROM v_credit_base
""").fetchdf()
con.close()

assert len(df) == 30000, f"Expected 30,000 rows, got {len(df)}"
df["is_dormant"] = df["activity_status"].str.startswith("1 Dormant")
df["clean_nondormant"] = (~df["is_dormant"]) & (df["stressed"] == 0)
df["priority_a"] = (
    df["clean_nondormant"]
    & (df["avg_utilization"] >= 0.01)
    & (df["avg_utilization"] < 0.10)
    & (df["LIMIT_BAL"] >= 150000)
)
df["limit_300kplus"] = (df["LIMIT_BAL"] >= 300000).astype(int)
df["age10"] = df["AGE"] / 10.0
df["male"] = (df["SEX"] == 1).astype(int)
df["uniplus"] = df["EDUCATION"].isin([1, 2]).astype(int)
df["married"] = (df["MARRIAGE"] == 1).astype(int)

# ---------------------------------------------------------------------------
# 3) Model 1: what separates Priority A from other clean high-limit accounts?
#    Pool restricted to clean non-dormant accounts with LIMIT_BAL >= 150K,
#    because accounts below 150K cannot be Priority A by rule (would cause
#    perfect separation / degenerate MLE if included).
# ---------------------------------------------------------------------------
m1_data = df[df["clean_nondormant"] & (df["LIMIT_BAL"] >= 150000)].copy()
m1_data["y_priority_a"] = m1_data["priority_a"].astype(int)
m1_formula = (
    "y_priority_a ~ limit_300kplus + age10 + male + uniplus + married"
    " + positive_bill_months + no_cons_months + revolving_months"
)
m1_drivers = [
    ("limit_300kplus", "limit_300kplus"),
    ("age10", "age10"),
    ("male", "male"),
    ("uniplus", "uniplus"),
    ("married", "married"),
    ("positive_bill_months", "positive_bill_months"),
    ("no_cons_months", "no_cons_months"),
    ("revolving_months", "revolving_months"),
]
m1_fit, m1_coef, m1_rank, m1_stats = fit_binary_logit(
    m1_data,
    m1_formula,
    "y_priority_a",
    "Priority A separation (clean high-limit accounts)",
    m1_drivers,
    "Descriptive logit; comparison pool = clean non-dormant, LIMIT_BAL >= 150K; util band excluded from predictors.",
)

# ---------------------------------------------------------------------------
# 4) Model 2: what separates defaulters inside Priority A? (risk driver check)
# ---------------------------------------------------------------------------
m2_data = df[df["priority_a"]].copy()
m2_data["util_sub"] = np.select(
    [m2_data["avg_utilization"] < 0.03, m2_data["avg_utilization"] < 0.05],
    ["1-3%", "3-5%"],
    default="5-10%",
)
m2_formula = (
    "default_flag ~ limit_300kplus + age10 + male + uniplus + married"
    " + C(util_sub, Treatment('5-10%')) + positive_bill_months + no_cons_months"
)
m2_drivers = [
    ("limit_300kplus", "limit_300kplus"),
    ("age10", "age10"),
    ("male", "male"),
    ("uniplus", "uniplus"),
    ("married", "married"),
    ("util_sub", "C(util_sub, Treatment('5-10%'))"),
    ("positive_bill_months", "positive_bill_months"),
    ("no_cons_months", "no_cons_months"),
]
m2_fit, m2_coef, m2_rank, m2_stats = fit_binary_logit(
    m2_data,
    m2_formula,
    "default_flag",
    "Default within Priority A",
    m2_drivers,
    "Descriptive logit; outcome = observed next-month default flag; in-sample and 5-fold CV AUC reported.",
)

models_summary = pd.DataFrame([m1_stats, m2_stats])
models_summary.to_csv(OUT / "04_07_models_summary.csv", index=False)
m1_coef.to_csv(OUT / "04_08_priority_a_driver_coefficients.csv", index=False)
m1_rank.to_csv(OUT / "04_09_priority_a_driver_ranking.csv", index=False)
m2_coef.to_csv(OUT / "04_10_priority_a_default_coefficients.csv", index=False)
m2_rank.to_csv(OUT / "04_11_priority_a_default_ranking.csv", index=False)

for title, frame in [
    ("Model summary", models_summary),
    ("Priority A separation - coefficients", m1_coef),
    ("Priority A separation - drop-one LR ranking", m1_rank),
    ("Default within Priority A - coefficients", m2_coef),
    ("Default within Priority A - drop-one LR ranking", m2_rank),
]:
    block = f"=== {title} ===\n{frame.to_string(index=False)}\n"
    print(block)
    log_lines.append(block)

# ---------------------------------------------------------------------------
# 5) Illustrative opportunity sizing (all amounts nominal NT$, 2005 proxy)
# ---------------------------------------------------------------------------
target_masks = {
    "Priority A - full": df["priority_a"],
    "Priority A - 300K+ phase 1": df["priority_a"] & (df["LIMIT_BAL"] >= 300000),
    "Priority A - 150K-300K": df["priority_a"] & (df["LIMIT_BAL"] < 300000),
}
target_inputs = {}
for name, mask in target_masks.items():
    sub = df[mask]
    target_inputs[name] = {
        "accounts": int(len(sub)),
        "default_events": int(sub["default_flag"].sum()),
        "default_rate": float(sub["default_flag"].mean()),
        "avg_limit_ntd": float(sub["LIMIT_BAL"].mean()),
        "avg_utilization": float(sub["avg_utilization"].mean()),
        "avg_monthly_bill_ntd": float(sub["avg_monthly_bill_ntd"].mean()),
        "avg_headroom": float(sub["unused_headroom_ntd"].mean()),
        "total_headroom_ntd": float(sub["unused_headroom_ntd"].sum()),
    }

# Cross-check against the SQL sizing table.
sql_sizing = sql04_results["06_sizing_inputs"].copy()
sql_sizing["target_group"] = sql_sizing["target_group"].str.replace(r"^\d\s+", "", regex=True)
for group_name, sql_row in sql_sizing.set_index("target_group").iterrows():
    assert int(sql_row["accounts"]) == target_inputs[group_name]["accounts"], group_name

# Scenario table for all targets
scenario_rows = []
for target_name, inputs in target_inputs.items():
    for scenario_name, params in SCENARIOS.items():
        res = size_target(inputs, **params)
        scenario_rows.append({
            "target_group": target_name,
            "scenario": scenario_name,
            "accounts": inputs["accounts"],
            "default_rate_pct": round(inputs["default_rate"] * 100, 2),
            "avg_unused_headroom_ntd": round(inputs["avg_headroom"], 0),
            "activation_rate_pct": round(params["activation_rate"] * 100, 1),
            "headroom_conversion_pct_monthly": round(params["headroom_conversion"] * 100, 2),
            "revenue_yield_pct": round(params["revenue_yield"] * 100, 2),
            "lgd_pct": round(params["lgd"] * 100, 0),
            "cost_per_targeted_ntd": params["cost_per_targeted"],
            "horizon_months": HORIZON_MONTHS,
            "responders": round(res["responders"], 1),
            "monthly_incremental_spend_per_responder_ntd": round(res["monthly_incremental_spend_per_responder_ntd"], 0),
            "monthly_incremental_spend_ntd": round(res["monthly_incremental_spend_ntd"], 0),
            "revenue_before_credit_loss_ntd": round(res["revenue_before_credit_loss_ntd"], 0),
            "incremental_loss_proxy_ntd": round(res["incremental_loss_proxy_ntd"], 0),
            "campaign_cost_ntd": round(res["campaign_cost_ntd"], 0),
            "net_contribution_ntd": round(res["net_contribution_ntd"], 0),
            "net_per_targeted_account_ntd": round(res["net_per_targeted_account_ntd"], 0),
        })
scenario_df = pd.DataFrame(scenario_rows)
scenario_df.to_csv(OUT / "04_12_opportunity_scenarios.csv", index=False)

# Full factorial sensitivity grid for Priority A - full
grid_rows = []
for activation_rate in [0.10, 0.15, 0.20]:
    for headroom_conversion in [0.005, 0.010, 0.015, 0.020, 0.025]:
        for revenue_yield in [0.01, 0.02, 0.03]:
            for lgd in [0.30, 0.50, 0.70]:
                for cost_per_targeted in [0, 25, 50]:
                    res = size_target(
                        target_inputs["Priority A - full"],
                        activation_rate=activation_rate,
                        headroom_conversion=headroom_conversion,
                        revenue_yield=revenue_yield,
                        lgd=lgd,
                        cost_per_targeted=cost_per_targeted,
                    )
                    grid_rows.append({
                        "activation_rate_pct": round(activation_rate * 100, 1),
                        "headroom_conversion_pct_monthly": round(headroom_conversion * 100, 2),
                        "revenue_yield_pct": round(revenue_yield * 100, 2),
                        "lgd_pct": round(lgd * 100, 0),
                        "cost_per_targeted_ntd": cost_per_targeted,
                        "monthly_incremental_spend_ntd": round(res["monthly_incremental_spend_ntd"], 0),
                        "net_contribution_ntd": round(res["net_contribution_ntd"], 0),
                        "net_per_targeted_account_ntd": round(res["net_per_targeted_account_ntd"], 0),
                        "profitable": int(res["net_contribution_ntd"] > 0),
                    })
grid_df = pd.DataFrame(grid_rows)
grid_df.to_csv(OUT / "04_13_sensitivity_grid_priority_a.csv", index=False)

base_params = SCENARIOS["Base"]
base_a_full = size_target(target_inputs["Priority A - full"], **base_params)

# One-way sensitivity around base (Priority A - full)
levers = [
    ("Revenue yield on incremental spend", "revenue_yield", 0.01, 0.03, "share of spend"),
    ("Headroom conversion (monthly % of unused headroom)", "headroom_conversion", 0.005, 0.025, "share of headroom"),
    ("Campaign cost per targeted account", "cost_per_targeted", 0, 50, "NT$"),
    ("Activation rate (% of targeted accounts)", "activation_rate", 0.10, 0.20, "share of targeted"),
    ("Loss given default (LGD)", "lgd", 0.30, 0.70, "share of exposure"),
]
one_way_rows = []
for label, key, low_val, high_val, unit in levers:
    low_params = dict(base_params)
    low_params[key] = low_val
    high_params = dict(base_params)
    high_params[key] = high_val
    net_low = size_target(target_inputs["Priority A - full"], **low_params)["net_contribution_ntd"]
    net_high = size_target(target_inputs["Priority A - full"], **high_params)["net_contribution_ntd"]
    one_way_rows.append({
        "assumption": label,
        "low_value": low_val,
        "base_value": base_params[key],
        "high_value": high_val,
        "unit": unit,
        "net_at_low_value_ntd": round(net_low, 0),
        "net_at_base_value_ntd": round(base_a_full["net_contribution_ntd"], 0),
        "net_at_high_value_ntd": round(net_high, 0),
        "swing_ntd": round(abs(net_high - net_low), 0),
    })
one_way_df = pd.DataFrame(one_way_rows).sort_values("swing_ntd", ascending=False).reset_index(drop=True)
one_way_df.insert(0, "rank", np.arange(1, len(one_way_df) + 1))
one_way_df.to_csv(OUT / "04_14_one_way_sensitivity.csv", index=False)

# Break-even values holding all other base assumptions fixed (Priority A - full)
N = target_inputs["Priority A - full"]["accounts"]
pd_a = target_inputs["Priority A - full"]["default_rate"]
h = target_inputs["Priority A - full"]["avg_headroom"]
a0 = base_params["activation_rate"]
conv0 = base_params["headroom_conversion"]
y0 = base_params["revenue_yield"]
lgd0 = base_params["lgd"]
c0 = base_params["cost_per_targeted"]
per_targeted_contribution_ex_cost = a0 * conv0 * h * (HORIZON_MONTHS * y0 - pd_a * lgd0)
break_even_rows = [
    {
        "assumption": "Activation rate",
        "unit": "share of targeted accounts",
        "base_value": a0,
        "break_even_value": c0 / (conv0 * h * (HORIZON_MONTHS * y0 - pd_a * lgd0)),
        "must_be": "above",
    },
    {
        "assumption": "Headroom conversion (monthly)",
        "unit": "share of unused headroom",
        "base_value": conv0,
        "break_even_value": c0 / (a0 * h * (HORIZON_MONTHS * y0 - pd_a * lgd0)),
        "must_be": "above",
    },
    {
        "assumption": "Revenue yield on incremental spend",
        "unit": "share of spend",
        "base_value": y0,
        "break_even_value": (c0 / (a0 * conv0 * h) + pd_a * lgd0) / HORIZON_MONTHS,
        "must_be": "above",
    },
    {
        "assumption": "Horizon",
        "unit": "months",
        "base_value": HORIZON_MONTHS,
        "break_even_value": (c0 / (a0 * conv0 * h) + pd_a * lgd0) / y0,
        "must_be": "above",
    },
    {
        "assumption": "Loss given default (LGD)",
        "unit": "share of exposure",
        "base_value": lgd0,
        "break_even_value": (HORIZON_MONTHS * y0 - c0 / (a0 * conv0 * h)) / pd_a,
        "must_be": "below",
    },
    {
        "assumption": "Default rate (next-month flag used as horizon proxy)",
        "unit": "share of accounts",
        "base_value": pd_a,
        "break_even_value": (HORIZON_MONTHS * y0 - c0 / (a0 * conv0 * h)) / lgd0,
        "must_be": "below",
    },
    {
        "assumption": "Campaign cost per targeted account",
        "unit": "NT$",
        "base_value": c0,
        "break_even_value": per_targeted_contribution_ex_cost,
        "must_be": "below",
    },
]
break_even_df = pd.DataFrame(break_even_rows)
break_even_df["base_is_safe"] = np.where(
    break_even_df["must_be"] == "above",
    break_even_df["base_value"] > break_even_df["break_even_value"],
    break_even_df["base_value"] < break_even_df["break_even_value"],
)
break_even_df["base_value_display"] = np.where(
    break_even_df["unit"].isin(["share of targeted accounts", "share of unused headroom", "share of spend", "share of exposure", "share of accounts"]),
    (break_even_df["base_value"] * 100).round(2).astype(str) + "%",
    break_even_df["base_value"].round(2).astype(str),
)
break_even_df["break_even_display"] = np.where(
    break_even_df["unit"].isin(["share of targeted accounts", "share of unused headroom", "share of spend", "share of exposure", "share of accounts"]),
    (break_even_df["break_even_value"] * 100).round(2).astype(str) + "%",
    break_even_df["break_even_value"].round(2).astype(str),
)

break_even_out = break_even_df[[
    "assumption", "unit", "base_value", "break_even_value", "must_be",
    "base_is_safe", "base_value_display", "break_even_display",
]].copy()
for col in ["base_value", "break_even_value"]:
    break_even_out[col] = break_even_out[col].round(4)
break_even_out.to_csv(OUT / "04_15_break_even.csv", index=False)

sizing_summary = pd.DataFrame([{
    "grid_scenarios": len(grid_df),
    "grid_share_profitable_pct": round(grid_df["profitable"].mean() * 100, 1),
    "grid_net_p05_ntd": round(grid_df["net_contribution_ntd"].quantile(0.05), 0),
    "grid_net_median_ntd": round(grid_df["net_contribution_ntd"].median(), 0),
    "grid_net_p95_ntd": round(grid_df["net_contribution_ntd"].quantile(0.95), 0),
    "grid_net_min_ntd": round(grid_df["net_contribution_ntd"].min(), 0),
    "grid_net_max_ntd": round(grid_df["net_contribution_ntd"].max(), 0),
}])

for title, frame in [
    ("Illustrative opportunity scenarios", scenario_df),
    ("Sensitivity grid summary (Priority A - full)", sizing_summary),
    ("One-way sensitivity around Base (Priority A - full)", one_way_df),
    ("Break-even assumptions around Base (Priority A - full)", break_even_out),
]:
    block = f"=== {title} ===\n{frame.to_string(index=False)}\n"
    print(block)
    log_lines.append(block)

log_lines.append(
    "NOTE: Sizing is illustrative NT$ arithmetic on 2005 Taiwan proxy data; "
    "it is not a company forecast, revenue commitment, or causal estimate.\n"
)
summary_path = OUT / "04_step3_summary.txt"
summary_path.write_text("\n".join(log_lines), encoding="utf-8")
print(f"Wrote {summary_path}")
