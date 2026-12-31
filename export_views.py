#!/usr/bin/env python3
"""
Runs the reporting views in sql/03_views.sql against the CSVs in out/ using SQLite
(built into Python, no database to install) and saves each view as out/v_*.csv.

    python export_views.py

Use this when loading CSVs straight into Power BI.
"""
import os
import re
import sqlite3

import pandas as pd

OUT = "out"
con = sqlite3.connect(":memory:")
for f in sorted(os.listdir(OUT)):
    if f.endswith(".csv") and not f.startswith("v_"):
        pd.read_csv(os.path.join(OUT, f)).to_sql(f[:-4], con, index=False)

sql = open(os.path.join("sql", "03_views.sql")).read().replace("wfm.", "")
con.executescript(sql)
views = re.findall(r"CREATE VIEW\s+(\w+)", sql)
for v in views:
    df = pd.read_sql(f"SELECT * FROM {v}", con)
    df.to_csv(os.path.join(OUT, f"{v}.csv"), index=False)
    print(f"{v:22s} {len(df):>6,d} rows")
