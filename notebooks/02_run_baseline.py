"""Run the base view SQL and Step 1 baseline queries; export CSVs and a summary."""
from pathlib import Path
import re
import duckdb

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
DB = ROOT / "credit_activation.duckdb"

con = duckdb.connect(str(DB))

# 1) Create/refresh the shared base view
view_sql = (ROOT / "sql" / "01_base_view.sql").read_text(encoding="utf-8")
con.execute(view_sql)
print("Base view created/refreshed: v_credit_base")
print("View row count:", con.execute("SELECT COUNT(*) FROM v_credit_base").fetchone()[0])

# 2) Parse and run the baseline queries
sql_text = (ROOT / "sql" / "02_baseline_profile.sql").read_text(encoding="utf-8")
parts = re.split(r"(?m)^-- @query:\s*(\S+)\s*$", sql_text)
queries = {}
for i in range(1, len(parts), 2):
    queries[parts[i].strip()] = parts[i + 1].strip()

log_lines = []
for name, q in queries.items():
    df = con.execute(q).fetchdf()
    csv_path = OUT / f"02_{name}.csv"
    df.to_csv(csv_path, index=False)
    block = f"=== {name} ===\n{df.to_string(index=False)}\n"
    print(block)
    log_lines.append(block)
    log_lines.append(f"Saved: {csv_path}\n")

con.close()
summary_path = OUT / "02_baseline_summary.txt"
summary_path.write_text("\n".join(log_lines), encoding="utf-8")
print(f"Wrote {summary_path}")
