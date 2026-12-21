"""Step 4a: generate portfolio charts for the Excel one-pager and deck."""
from pathlib import Path

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle
from matplotlib.ticker import NullLocator
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
CHARTS = ROOT / "charts"
CHARTS.mkdir(exist_ok=True)
DB = ROOT / "credit_activation.duckdb"

NAVY = "#14213D"
TEAL = "#2A9D8F"
GOLD = "#E9C46A"
ORANGE = "#F4A261"
CORAL = "#E76F51"
SLATE = "#6C757D"
LIGHT = "#F4F6F8"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 12,
    "axes.titleweight": "bold",
    "axes.labelsize": 10,
    "axes.edgecolor": "#D0D5DD",
    "axes.labelcolor": NAVY,
    "text.color": NAVY,
    "xtick.color": NAVY,
    "ytick.color": NAVY,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
    "savefig.dpi": 200,
    "text.parse_math": False,
})

RISK_CMAP = LinearSegmentedColormap.from_list("risk", [TEAL, GOLD, CORAL])


def add_source(fig, text: str):
    fig.text(0.01, 0.012, text, fontsize=7.5, color=SLATE, ha="left", va="bottom")


# ---------------------------------------------------------------------------
# 1) Activity + repayment stress
# ---------------------------------------------------------------------------
activity = pd.read_csv(OUT / "02_02_activity_status.csv")
clean_stressed = pd.read_csv(OUT / "03_02_clean_vs_stressed_by_utilization.csv")

activity["short"] = (
    activity["activity_status"]
    .str.replace(r"^\d\s+", "", regex=True)
    .str.replace(r"\s*\(.*\)$", "", regex=True)
)
activity = activity.sort_values("default_rate_pct", ascending=True)

fig, axes = plt.subplots(1, 2, figsize=(11.2, 4.7), gridspec_kw={"width_ratios": [0.9, 1.1]})

ax = axes[0]
colors = [CORAL if s == "Dormant" else SLATE for s in activity["short"]]
bars = ax.barh(activity["short"], activity["default_rate_pct"], color=colors, height=0.62)
for bar, row in zip(bars, activity.itertuples()):
    ax.text(
        bar.get_width() + 0.8, bar.get_y() + bar.get_height() / 2,
        f"{row.default_rate_pct:.1f}%  |  {row.accounts:,} ({row.share_pct:.1f}%)",
        va="center", fontsize=8.2, color=NAVY,
    )
ax.set_xlim(0, 50)
ax.set_xlabel("Observed default rate (%)")
ax.set_title("Default rate by activity status", loc="left")
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="x", color="#E5E7EB", linewidth=0.7)
ax.set_axisbelow(True)

ax = axes[1]
util_order = ["1 low (<10%)", "2 mid (10-30%)", "3 high (30%+)"]
util_labels = ["Low\n<10%", "Mid\n10-30%", "High\n30%+"]
x = np.arange(len(util_order))
width = 0.34
clean = [clean_stressed[(clean_stressed.util_group == u) & (clean_stressed.pay_group.str.contains("clean"))]["default_rate_pct"].iloc[0] for u in util_order]
stressed = [clean_stressed[(clean_stressed.util_group == u) & (clean_stressed.pay_group.str.contains("stressed"))]["default_rate_pct"].iloc[0] for u in util_order]
clean_n = [int(clean_stressed[(clean_stressed.util_group == u) & (clean_stressed.pay_group.str.contains("clean"))]["accounts"].iloc[0]) for u in util_order]
stressed_n = [int(clean_stressed[(clean_stressed.util_group == u) & (clean_stressed.pay_group.str.contains("stressed"))]["accounts"].iloc[0]) for u in util_order]

b1 = ax.bar(x - width / 2, clean, width, label="Clean (no delay)", color=TEAL)
b2 = ax.bar(x + width / 2, stressed, width, label="Stressed (any delay)", color=CORAL)
for bars_group, ns in [(b1, clean_n), (b2, stressed_n)]:
    for bar, n in zip(bars_group, ns):
        ax.text(
            bar.get_x() + bar.get_width() / 2, bar.get_height() + 1.0,
            f"{bar.get_height():.1f}%\nn={n:,}", ha="center", va="bottom", fontsize=7.8, color=NAVY,
        )
ax.set_xticks(x)
ax.set_xticklabels(util_labels)
ax.set_ylim(0, 58)
ax.set_ylabel("Observed default rate (%)")
ax.set_title("Repayment stress dominates risk", loc="left")
ax.legend(frameon=False, loc="upper left", fontsize=8.5)
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", color="#E5E7EB", linewidth=0.7)
ax.set_axisbelow(True)

fig.text(0.01, 0.955, "Dormant is small and high-risk; low-utilization clean users are the bigger, safer pool",
         fontsize=12.5, fontweight="bold", color=NAVY)
add_source(fig, "Clean non-dormant, 6-month window. Source: UCI Default of Credit Card Clients (Taiwan, 2005); analysis outputs 02_02, 03_02.")
fig.tight_layout(rect=[0, 0.04, 1, 0.93])
fig.savefig(CHARTS / "01_activity_and_repayment.png", bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------------------
# 2) Clean, non-dormant limit x utilization matrix
# ---------------------------------------------------------------------------
con = duckdb.connect(str(DB), read_only=True)
matrix = con.execute("""
WITH s AS (
  SELECT
    *,
    CASE WHEN GREATEST(PAY_0, PAY_2, PAY_3, PAY_4, PAY_5, PAY_6) > 0 THEN 1 ELSE 0 END AS stressed
  FROM v_credit_base
  WHERE activity_status NOT LIKE '1 Dormant%'
)
SELECT
  CASE
    WHEN LIMIT_BAL < 50000 THEN '1 <50K'
    WHEN LIMIT_BAL < 150000 THEN '2 50K-150K'
    WHEN LIMIT_BAL < 300000 THEN '3 150K-300K'
    ELSE '4 300K+'
  END AS limit_band,
  utilization_band,
  COUNT(*) AS accounts,
  ROUND(AVG(default_flag) * 100, 1) AS default_rate_pct
FROM s
WHERE stressed = 0
GROUP BY 1, 2
ORDER BY 1, 2
""").fetchdf()
con.close()
matrix.to_csv(OUT / "step4_clean_limit_util_matrix.csv", index=False)

row_order = ["1 <50K", "2 50K-150K", "3 150K-300K", "4 300K+"]
row_labels = ["<50K", "50K–150K", "150K–300K", "300K+"]
col_order = ["1 ~0%", "2 1-10%", "3 10-30%", "4 30-60%", "5 60-90%", "6 90%+"]
col_labels = ["~0%", "1–10%", "10–30%", "30–60%", "60–90%", "90%+"]

rate = matrix.pivot(index="limit_band", columns="utilization_band", values="default_rate_pct").reindex(index=row_order, columns=col_order)
counts = matrix.pivot(index="limit_band", columns="utilization_band", values="accounts").reindex(index=row_order, columns=col_order)

fig, ax = plt.subplots(figsize=(10.8, 5.1))
im = ax.imshow(rate.values, cmap=RISK_CMAP, aspect="auto", vmin=5, vmax=40)
for i in range(rate.shape[0]):
    for j in range(rate.shape[1]):
        val = rate.values[i, j]
        n = counts.values[i, j]
        txt_color = "white" if val >= 25 else NAVY
        ax.text(j, i, f"{val:.1f}%\nn={int(n):,}", ha="center", va="center", fontsize=8.6,
                color=txt_color, fontweight="bold" if val >= 25 else "normal")
ax.set_xticks(np.arange(len(col_labels)))
ax.set_xticklabels(col_labels)
ax.set_yticks(np.arange(len(row_labels)))
ax.set_yticklabels(row_labels)
ax.set_xlabel("Average utilization band")
ax.set_ylabel("Credit limit band (NT$)")
ax.set_title("Default rate by limit and utilization — clean, non-dormant accounts", loc="left", pad=12)
ax.tick_params(length=0)
for spine in ax.spines.values():
    spine.set_visible(False)
# Priority A cells: 1-10% utilization (column index 1), limits >= 150K (rows 2, 3)
ax.add_patch(Rectangle((0.5, 1.5), 1.0, 2.0, fill=False, edgecolor=NAVY, linewidth=3.0, zorder=5))
cbar = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
cbar.set_label("Observed default rate (%)")
cbar.outline.set_visible(False)
add_source(fig, "Cell = default % / accounts. Navy outline = Priority A (clean, non-dormant, 1–10% utilization, limit ≥ NT$150K). Source: analysis output step4_clean_limit_util_matrix.csv.")
fig.tight_layout(rect=[0, 0.04, 1, 1])
fig.savefig(CHARTS / "02_clean_limit_util_heatmap.png", bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------------------
# 3) Driver ranking for Priority A separation
# ---------------------------------------------------------------------------
ranking = pd.read_csv(OUT / "04_09_priority_a_driver_ranking.csv")
short_driver = {
    "revolving_months": "Revolving months",
    "positive_bill_months": "Positive-bill months",
    "no_cons_months": "No-consumption months",
    "age10": "Age (per 10 yrs)",
    "limit_300kplus": "Limit ≥ NT$300K",
    "male": "Male",
    "uniplus": "University+",
    "married": "Married",
}
ranking["label"] = ranking["driver"].map(short_driver)
ranking["or_text"] = ranking["effect_summary"].str.replace("OR ", "OR ", regex=False)
ranking = ranking.sort_values("rank", ascending=False)

fig, ax = plt.subplots(figsize=(10.8, 4.9))
y = np.arange(len(ranking))
xmin = 0.2
ax.hlines(y, xmin, ranking["lr_chi2"], color="#CBD5E1", linewidth=3.2, zorder=1)
colors = [TEAL if d in ("revolving_months", "positive_bill_months") else NAVY for d in ranking["driver"]]
ax.scatter(ranking["lr_chi2"], y, s=65, color=colors, zorder=3)
for yi, row in zip(y, ranking.itertuples()):
    lr_text = f"{row.lr_chi2:,.0f}" if row.lr_chi2 >= 10 else f"{row.lr_chi2:.1f}"
    ax.text(row.lr_chi2 * 1.13, yi, f"{lr_text}  ({row.or_text})", va="center", fontsize=8.3, color=NAVY)
ax.set_xscale("log")
ax.set_xlim(xmin, 8000)
ax.set_xticks([1, 10, 100, 1000])
ax.set_xticklabels(["1", "10", "100", "1,000"])
ax.xaxis.set_minor_locator(NullLocator())
ax.set_yticks(y)
ax.set_yticklabels(ranking["label"])
ax.set_xlabel("Drop-one likelihood-ratio χ² (log scale) — higher = stronger separation")
ax.grid(axis="x", color="#E5E7EB", linewidth=0.7, which="major")
ax.set_axisbelow(True)
ax.spines[["top", "right", "left"]].set_visible(False)
ax.tick_params(axis="y", length=0)
fig.text(0.01, 0.945, "Payment behaviour and limit separate Priority A; demographics are weak", fontsize=12.5, fontweight="bold", color=NAVY)
add_source(fig, "Logit, n=10,924 clean high-limit accounts; pseudo-R² 0.167; 5-fold CV AUC 0.769. OR = odds ratio. Descriptive, not causal. Source: 04_09.")
fig.tight_layout(rect=[0, 0.04, 1, 0.91])
fig.savefig(CHARTS / "03_driver_ranking.png", bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------------------
# 4) Risk grid inside Priority A
# ---------------------------------------------------------------------------
risk = pd.read_csv(OUT / "04_05_priority_a_limit_x_util_risk.csv")
risk["limit_short"] = risk["limit_band"].map({"1 150K-300K": "150K–300K", "2 300K+": "300K+"})
risk["util_short"] = risk["util_sub_band"].map({"1 1-3%": "1–3%", "2 3-5%": "3–5%", "3 5-10%": "5–10%"})
row_order2 = ["300K+", "150K–300K"]
col_order2 = ["1–3%", "3–5%", "5–10%"]
risk_rate = risk.pivot(index="limit_short", columns="util_short", values="default_rate_pct").reindex(index=row_order2, columns=col_order2)
risk_n = risk.pivot(index="limit_short", columns="util_short", values="accounts").reindex(index=row_order2, columns=col_order2)

fig, ax = plt.subplots(figsize=(7.6, 4.6))
im = ax.imshow(risk_rate.values, cmap=RISK_CMAP, aspect="auto", vmin=5, vmax=12)
for i in range(risk_rate.shape[0]):
    for j in range(risk_rate.shape[1]):
        val = risk_rate.values[i, j]
        n = risk_n.values[i, j]
        ax.text(j, i, f"{val:.1f}%\nn={int(n):,}", ha="center", va="center", fontsize=10,
                color="white" if val >= 10.5 else NAVY, fontweight="bold")
ax.set_xticks(np.arange(len(col_order2)))
ax.set_xticklabels(col_order2)
ax.set_yticks(np.arange(len(row_order2)))
ax.set_yticklabels(row_order2)
ax.set_xlabel("Utilization sub-band")
ax.set_ylabel("Credit limit band (NT$)")
ax.set_title("Default rate inside Priority A", loc="left", pad=12)
ax.tick_params(length=0)
for spine in ax.spines.values():
    spine.set_visible(False)
ax.add_patch(Rectangle((-0.5, -0.5), 2.0, 1.0, fill=False, edgecolor=NAVY, linewidth=2.5, zorder=5))
cbar = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.03)
cbar.set_label("Observed default rate (%)")
cbar.outline.set_visible(False)
add_source(fig, "Observed next-month default rate; outlined cells are lower risk. No observable model ranks risk well (CV AUC 0.559). Source: 04_05.")
fig.tight_layout(rect=[0, 0.05, 1, 1])
fig.savefig(CHARTS / "04_priority_a_risk_grid.png", bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------------------
# 5) Scenario sizing
# ---------------------------------------------------------------------------
scen = pd.read_csv(OUT / "04_12_opportunity_scenarios.csv")
target_order = ["Priority A - full", "Priority A - 300K+ phase 1", "Priority A - 150K-300K"]
target_label = {
    "Priority A - full": "Priority A\nfull (3,818)",
    "Priority A - 300K+ phase 1": "Priority A\n300K+ (1,538)",
    "Priority A - 150K-300K": "Priority A\n150K–300K (2,280)",
}
scenario_order = ["Downside", "Base", "Upside"]
scenario_colors = {"Downside": CORAL, "Base": TEAL, "Upside": NAVY}
fig, ax = plt.subplots(figsize=(10.8, 4.7))
x = np.arange(len(target_order))
width = 0.25
for k, scenario in enumerate(scenario_order):
    vals = []
    for target in target_order:
        row = scen[(scen.target_group == target) & (scen.scenario == scenario)].iloc[0]
        vals.append(row["net_contribution_ntd"] / 1000.0)
    bars = ax.bar(x + (k - 1) * width, vals, width, label=scenario, color=scenario_colors[scenario])
    for bar, val in zip(bars, vals):
        va = "bottom" if val >= 0 else "top"
        offset = 18 if val >= 0 else -22
        ax.text(bar.get_x() + bar.get_width() / 2, val + offset / 10.0, f"{val:+.1f}K",
                ha="center", va=va, fontsize=7.8, color=NAVY, fontweight="bold" if scenario == "Base" else "normal")
ax.axhline(0, color=NAVY, linewidth=1.0)
ax.set_xticks(x)
ax.set_xticklabels([target_label[t] for t in target_order])
ax.set_ylabel("Net contribution over 6 months (NT$ thousands)")
ax.set_title("Illustrative net contribution by target and scenario", loc="left", pad=12)
ax.legend(frameon=False, ncol=3, loc="upper left", fontsize=8.5)
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", color="#E5E7EB", linewidth=0.7)
ax.set_axisbelow(True)
ax.set_ylim(-260, 950)
add_source(fig, "Illustrative NT$ (2005 proxy), 6-month horizon; not a forecast. Base: 15% activation, 1.5% headroom/mo, 2% yield, 50% LGD, NT$25/targeted. Source: 04_12.")
fig.tight_layout(rect=[0, 0.04, 1, 1])
fig.savefig(CHARTS / "05_scenario_sizing.png", bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------------------
# 6) One-way sensitivity
# ---------------------------------------------------------------------------
sens = pd.read_csv(OUT / "04_14_one_way_sensitivity.csv")
label_map = {
    "Revenue yield on incremental spend": "Revenue yield\n1% → 3%",
    "Headroom conversion (monthly % of unused headroom)": "Headroom conversion\n0.5% → 2.5%/mo",
    "Campaign cost per targeted account": "Campaign cost\nNT$0 → NT$50",
    "Activation rate (% of targeted accounts)": "Activation rate\n10% → 20%",
    "Loss given default (LGD)": "LGD\n30% → 70%",
}
base_net = sens["net_at_base_value_ntd"].iloc[0] / 1000.0
sens = sens.sort_values("rank", ascending=False)
fig, ax = plt.subplots(figsize=(10.8, 4.7))
y = np.arange(len(sens))
for yi, row in zip(y, sens.itertuples()):
    lo, hi = sorted([row.net_at_low_value_ntd / 1000.0, row.net_at_high_value_ntd / 1000.0])
    ax.hlines(yi, lo, hi, color="#A7D9D2", linewidth=8, zorder=1)
    ax.scatter([lo, hi], [yi, yi], color=TEAL, s=36, zorder=3)
    ax.text(hi + 8, yi, f"swing NT${row.swing_ntd / 1000.0:,.0f}K", va="center", fontsize=8.2, color=NAVY)
ax.axvline(0, color=SLATE, linewidth=0.9, linestyle="--")
ax.axvline(base_net, color=NAVY, linewidth=1.2, linestyle=":")
ax.set_yticks(y)
ax.set_yticklabels(sens["assumption"].map(label_map))
ax.set_xlabel("Net contribution over 6 months (NT$ thousands); low/high input around Base")
ax.set_title("What moves the Base case? One-way sensitivity", loc="left", pad=12)
ax.set_xlim(-100, 335)
ax.spines[["top", "right", "left"]].set_visible(False)
ax.tick_params(axis="y", length=0)
ax.grid(axis="x", color="#E5E7EB", linewidth=0.7)
ax.set_axisbelow(True)
add_source(fig, "Priority A full; other assumptions held at Base; dotted line = Base (+NT$86.9K). Each bar spans net contribution at low/high input. Source: 04_14.")
fig.tight_layout(rect=[0, 0.04, 1, 1])
fig.savefig(CHARTS / "06_one_way_sensitivity.png", bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------------------
# 7) Deck-specific variants (larger type; no embedded title, slide carries it)
# ---------------------------------------------------------------------------
# 7a) Heatmap for slide 5
fig, ax = plt.subplots(figsize=(9.2, 4.7))
im = ax.imshow(rate.values, cmap=RISK_CMAP, aspect="auto", vmin=5, vmax=40)
for i in range(rate.shape[0]):
    for j in range(rate.shape[1]):
        val = rate.values[i, j]
        n = counts.values[i, j]
        txt_color = "white" if val >= 25 else NAVY
        ax.text(j, i, f"{val:.1f}%\nn={int(n):,}", ha="center", va="center", fontsize=10.2,
                color=txt_color, fontweight="bold" if val >= 25 else "normal")
ax.set_xticks(np.arange(len(col_labels)))
ax.set_xticklabels(col_labels, fontsize=11)
ax.set_yticks(np.arange(len(row_labels)))
ax.set_yticklabels(row_labels, fontsize=11)
ax.set_xlabel("Average utilization band", fontsize=11)
ax.set_ylabel("Credit limit band (NT$)", fontsize=11)
ax.tick_params(length=0)
for spine in ax.spines.values():
    spine.set_visible(False)
ax.add_patch(Rectangle((0.5, 1.5), 1.0, 2.0, fill=False, edgecolor=NAVY, linewidth=3.2, zorder=5))
cbar = fig.colorbar(im, ax=ax, fraction=0.028, pad=0.02)
cbar.set_label("Observed default rate (%)", fontsize=10)
cbar.ax.tick_params(labelsize=9)
cbar.outline.set_visible(False)
add_source(fig, "Cell = default % / accounts. Navy outline = Priority A (clean, non-dormant, 1–10% utilization, limit ≥ NT$150K). Source: step4_clean_limit_util_matrix.csv.")
fig.tight_layout(rect=[0, 0.055, 1, 1])
fig.savefig(CHARTS / "09_deck_heatmap.png", bbox_inches="tight")
plt.close(fig)

# 7b) Driver ranking for slide 6
fig, ax = plt.subplots(figsize=(8.6, 4.5))
y = np.arange(len(ranking))
xmin = 0.2
ax.hlines(y, xmin, ranking["lr_chi2"], color="#CBD5E1", linewidth=3.6, zorder=1)
colors = [TEAL if d in ("revolving_months", "positive_bill_months") else NAVY for d in ranking["driver"]]
ax.scatter(ranking["lr_chi2"], y, s=75, color=colors, zorder=3)
for yi, row in zip(y, ranking.itertuples()):
    lr_text = f"{row.lr_chi2:,.0f}" if row.lr_chi2 >= 10 else f"{row.lr_chi2:.1f}"
    ax.text(max(row.lr_chi2 * 1.15, 0.56), yi, f"{lr_text}  ({row.or_text})", va="center", fontsize=9.8, color=NAVY)
ax.set_xscale("log")
ax.set_xlim(xmin, 20000)
ax.set_xticks([1, 10, 100, 1000, 10000])
ax.set_xticklabels(["1", "10", "100", "1,000", "10,000"], fontsize=10)
ax.xaxis.set_minor_locator(NullLocator())
ax.set_yticks(y)
ax.set_yticklabels(ranking["label"], fontsize=11)
ax.set_xlabel("Drop-one LR χ² (log scale) — higher = stronger separation", fontsize=10.2)
ax.grid(axis="x", color="#E5E7EB", linewidth=0.7, which="major")
ax.set_axisbelow(True)
ax.spines[["top", "right", "left"]].set_visible(False)
ax.tick_params(axis="y", length=0)
add_source(fig, "Logit, n=10,924 clean high-limit accounts; pseudo-R² 0.167; 5-fold CV AUC 0.769. OR = odds ratio. Descriptive, not causal. Source: 04_09.")
fig.tight_layout(rect=[0, 0.055, 1, 1])
fig.savefig(CHARTS / "07_deck_driver_ranking.png", bbox_inches="tight")
plt.close(fig)

# 7c) Scenario sizing for slide 7
fig, ax = plt.subplots(figsize=(8.8, 4.5))
x = np.arange(len(target_order))
width = 0.25
for k, scenario in enumerate(scenario_order):
    vals = []
    for target in target_order:
        row = scen[(scen.target_group == target) & (scen.scenario == scenario)].iloc[0]
        vals.append(row["net_contribution_ntd"] / 1000.0)
    bars = ax.bar(x + (k - 1) * width, vals, width, label=scenario, color=scenario_colors[scenario])
    for bar, val in zip(bars, vals):
        va = "bottom" if val >= 0 else "top"
        offset = 22 if val >= 0 else -26
        ax.text(bar.get_x() + bar.get_width() / 2, val + offset / 10.0, f"{val:+.1f}K",
                ha="center", va=va, fontsize=9.6, color=NAVY, fontweight="bold" if scenario == "Base" else "normal")
ax.axhline(0, color=NAVY, linewidth=1.0)
ax.set_xticks(x)
ax.set_xticklabels([target_label[t] for t in target_order], fontsize=10.2)
ax.set_ylabel("Net contribution over 6 months (NT$ thousands)", fontsize=10.2)
ax.legend(frameon=False, ncol=3, loc="upper left", fontsize=9.8)
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", color="#E5E7EB", linewidth=0.7)
ax.set_axisbelow(True)
ax.set_ylim(-260, 980)
ax.tick_params(axis="y", labelsize=9.5)
add_source(fig, "Illustrative NT$ (2005 proxy), 6-month horizon; not a forecast. Base: 15% activation, 1.5% headroom/mo, 2% yield, 50% LGD, NT$25/targeted. Source: 04_12.")
fig.tight_layout(rect=[0, 0.055, 1, 1])
fig.savefig(CHARTS / "08_deck_scenario_sizing.png", bbox_inches="tight")
plt.close(fig)

print("Wrote charts:")
for p in sorted(CHARTS.glob("0*.png")):
    print(" -", p.name, f"({p.stat().st_size/1024:.0f} KB)")
print("Wrote:", OUT / "step4_clean_limit_util_matrix.csv")
print("\nClean limit x utilization matrix:")
print(matrix.to_string(index=False))
