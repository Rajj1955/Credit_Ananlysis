"""Step 1: inspect UCI credit-card Excel, convert to CSV, load DuckDB, validate."""
from pathlib import Path
import pandas as pd
import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
XLS = DATA / "default of credit card clients.xls"

lines = []
def log(msg=""):
    print(msg)
    lines.append(str(msg))

# 1) Inspect workbook and detect the real header row
xl = pd.ExcelFile(XLS)
log(f"Workbook sheets: {xl.sheet_names}")
raw = pd.read_excel(XLS, sheet_name=0, header=None)
log(f"Raw shape (no header): {raw.shape}")
log("Raw row 0 (UCI metadata): " + str([str(x) for x in raw.iloc[0].tolist()[:8]]) + " ...")
log("Raw row 1 (real header): " + str([str(x) for x in raw.iloc[1].tolist()[:8]]) + " ...")

header_candidates = [
    i for i in range(min(10, len(raw)))
    if raw.iloc[i].astype(str).str.contains("LIMIT_BAL", case=False, na=False).any()
]
assert header_candidates, "Could not locate header row containing LIMIT_BAL"
header_row = header_candidates[0]
log(f"Detected header row index: {header_row}")

df = pd.read_excel(XLS, sheet_name=0, header=header_row)
log(f"Loaded shape: {df.shape}")
log(f"Columns ({len(df.columns)}): {df.columns.tolist()}")

# 2) Normalise key column names
target_cols = [c for c in df.columns if str(c).strip().lower() == "default payment next month"]
assert len(target_cols) == 1, f"Target detection failed: {target_cols}"
df = df.rename(columns={target_cols[0]: "default_flag"})
assert "ID" in df.columns, "ID column not found"
df = df.rename(columns={"ID": "customer_id"})

expected = (
    ["customer_id", "LIMIT_BAL", "SEX", "EDUCATION", "MARRIAGE", "AGE",
     "PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6"]
    + [f"BILL_AMT{i}" for i in range(1, 7)]
    + [f"PAY_AMT{i}" for i in range(1, 7)]
    + ["default_flag"]
)
missing = [c for c in expected if c not in df.columns]
extra = [c for c in df.columns if c not in expected]
log(f"Missing expected columns: {missing}")
log(f"Unexpected columns: {extra}")
assert not missing and not extra, "Column mismatch vs UCI schema"

# 3) Basic data quality checks
log("\n=== BASIC CHECKS ===")
log(f"Rows: {len(df)}")
log(f"Columns: {len(df.columns)}")
log(f"Unique customer_id: {df['customer_id'].nunique()}")
log(f"Duplicate customer_id rows: {df['customer_id'].duplicated().sum()}")
log(f"Fully duplicated rows: {df.duplicated().sum()}")
log(f"Total null cells: {int(df.isna().sum().sum())}")
log("Nulls by column (nonzero): " + str(df.isna().sum()[df.isna().sum() > 0].to_dict()))
log("\nDtypes:")
log(df.dtypes.to_string())

log("\n=== TARGET ===")
log(df["default_flag"].value_counts().sort_index().to_string())
log(f"Default count: {int((df['default_flag'] == 1).sum())}")
log(f"Default rate: {df['default_flag'].mean() * 100:.2f}%")
assert set(df["default_flag"].unique()) <= {0, 1}, "Target must be binary"

log("\n=== CATEGORICAL VALUE COUNTS ===")
for c in ["SEX", "EDUCATION", "MARRIAGE"]:
    log(f"{c}:")
    log(df[c].value_counts(dropna=False).sort_index().to_string())

log("\n=== NUMERIC SUMMARY ===")
pay_status_cols = ["PAY_0", "PAY_2", "PAY_3", "PAY_4", "PAY_5", "PAY_6"]
num_cols = (["LIMIT_BAL", "AGE"] + pay_status_cols
            + [f"BILL_AMT{i}" for i in range(1, 7)]
            + [f"PAY_AMT{i}" for i in range(1, 7)])
log(df[num_cols].describe().T.to_string())

log("\n=== KNOWN QUIRKS / RANGES ===")
vals = sorted(set(df[pay_status_cols].stack().unique().tolist()))
log(f"PAY_x unique values across all status columns: {vals}")
for c in pay_status_cols:
    log(f"{c}: min={df[c].min()}, max={df[c].max()}, negatives={(df[c] < 0).sum()}, zero={(df[c] == 0).sum()}")
log("BILL_AMT negative / zero / positive counts:")
for i in range(1, 7):
    c = f"BILL_AMT{i}"
    log(f"  {c}: negative={(df[c] < 0).sum()}, zero={(df[c] == 0).sum()}, positive={(df[c] > 0).sum()}")
log("PAY_AMT zero / negative counts:")
for i in range(1, 7):
    c = f"PAY_AMT{i}"
    log(f"  {c}: zero={(df[c] == 0).sum()}, negative={(df[c] < 0).sum()}")
log(f"LIMIT_BAL min={df['LIMIT_BAL'].min()}, max={df['LIMIT_BAL'].max()}, zero_or_neg={(df['LIMIT_BAL'] <= 0).sum()}")
log(f"AGE min={df['AGE'].min()}, max={df['AGE'].max()}")

bill_cols = [f"BILL_AMT{i}" for i in range(1, 7)]
pay_cols = [f"PAY_AMT{i}" for i in range(1, 7)]
df["positive_bill_months"] = (df[bill_cols] > 0).sum(axis=1)
df["positive_pay_months"] = (df[pay_cols] > 0).sum(axis=1)
log("\n=== ACTIVITY PROXY DISTRIBUTION (positive bill months, Apr-Sep 2005) ===")
log(df["positive_bill_months"].value_counts().sort_index().to_string())
log("\n=== POSITIVE PAY MONTHS DISTRIBUTION ===")
log(df["positive_pay_months"].value_counts().sort_index().to_string())

# 4) Save clean CSV
csv_path = DATA / "credit_clients.csv"
df.to_csv(csv_path, index=False)
log(f"\nSaved cleaned CSV: {csv_path} ({csv_path.stat().st_size} bytes)")

# 5) Load DuckDB and verify
db_path = ROOT / "credit_activation.duckdb"
con = duckdb.connect(str(db_path))
con.execute("DROP TABLE IF EXISTS credit_clients")
con.execute(f"""
CREATE TABLE credit_clients AS
SELECT * FROM read_csv_auto('{csv_path.as_posix()}', header=true)
""")
log("\n=== DUCKDB LOAD CHECK ===")
log(con.execute("""
SELECT COUNT(*) AS rows,
       COUNT(DISTINCT customer_id) AS customers,
       ROUND(AVG(default_flag) * 100, 2) AS default_rate_pct,
       MIN(LIMIT_BAL) AS min_limit,
       MAX(LIMIT_BAL) AS max_limit
FROM credit_clients
""").fetchdf().to_string(index=False))
log("\n=== DUCKDB SUMMARIZE ===")
log(con.execute("SUMMARIZE credit_clients").fetchdf().to_string(index=False))
con.close()

(OUT / "01_validation.txt").write_text("\n".join(lines), encoding="utf-8")
print(f"\nWrote validation log: {OUT / '01_validation.txt'}")
