"""Run Step 2 segmentation queries; export CSVs and a summary."""
from pathlib import Path
import re
import duckdb

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
DB = ROOT / "credit_activation.duckdb"

con = duckdb.connect(str(DB))
con.execute((ROOT / "sql" / "01_base_view.sql").read_text(encoding="utf-8"))
print("Base view refreshed. Rows:", con.execute("SELECT COUNT(*) FROM v_credit_base").fetchone()[0])

sql_text = (ROOT / "sql" / "03_segments.sql").read_text(encoding="utf-8")
parts = re.split(r"(?m)^-- @query:\s*(\S+)\s*$", sql_text)
queries = {}
for i in range(1, len(parts), 2):
    queries[parts[i].strip()] = parts[i + 1].strip()

log_lines = []
for name, q in queries.items():
    df = con.execute(q).fetchdf()
    csv_path = OUT / f"03_{name}.csv"
    df.to_csv(csv_path, index=False)
    block = f"=== {name} ===\n{df.to_string(index=False)}\n"
    print(block)
    log_lines.append(block)
    log_lines.append(f"Saved: {csv_path}\n")

con.close()
summary_path = OUT / "03_step2_summary.txt"
summary_path.write_text("\n".join(log_lines), encoding="utf-8")
print(f"Wrote {summary_path}")
