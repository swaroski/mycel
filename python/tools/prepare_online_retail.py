"""Rebuilds solvers/inventory/example from the public Online Retail II data.

    python tools/prepare_online_retail.py online_retail_II.xlsx OUT_DIR

Download the workbook from https://archive.ics.uci.edu/dataset/502 (CC BY 4.0,
Daqing Chen, 2019). Needs pandas and openpyxl, which mycel itself does not.
Sales are real. Stock, costs and lead times are not in the source, so they are
made up here by the fixed rules below.
"""

import sys
import zlib
from pathlib import Path

import pandas as pd

source, out = Path(sys.argv[1]), Path(sys.argv[2])
if source.is_dir():  # the two sheets, already saved as CSV
    sheets = [pd.read_csv(f, dtype={"Invoice": str, "StockCode": str}) for f in sorted(source.glob("sheet*.csv"))]
else:
    sheets = list(pd.read_excel(source, sheet_name=None, dtype={"Invoice": str, "StockCode": str}).values())
rows = pd.concat(sheets).drop_duplicates()
rows["day"] = pd.to_datetime(rows["InvoiceDate"]).dt.normalize()
rows["StockCode"] = rows["StockCode"].str.upper()

# A sale cancelled the same day by the same customer was never demand.
key = ["Customer ID", "StockCode", "day", "Quantity"]
undone = rows[rows["Invoice"].str.startswith("C")].assign(Quantity=lambda d: -d["Quantity"])[key].drop_duplicates()
rows = rows.merge(undone.assign(undone=True), on=key, how="left")
rows = rows[rows["undone"].isna() & (rows["Quantity"] > 0) & (rows["Price"] > 0) & rows["StockCode"].str.match(r"^\d{5}[A-Z]*$")]

# Whole weeks, Saturday to Friday, ending on the last day of the data.
last = rows["day"].max()
rows["back"] = (last - rows["day"]).dt.days // 7
weeks = 105
rows = rows[rows["back"] < weeks]

# Products are chosen on the first 52 weeks only, so the choice knows nothing
# of the weeks used for testing: every second of the 120 with most revenue.
first = rows[rows["back"] >= weeks - 52]
revenue = (first["Quantity"] * first["Price"]).groupby(first["StockCode"]).sum()
chosen = sorted(revenue.sort_values(ascending=False, kind="stable").index[:120:2])
price = first.groupby("StockCode")["Price"].median()

sold = rows[rows["StockCode"].isin(chosen)].groupby(["back", "StockCode"])["Quantity"].sum().reset_index()
sold["date"] = (last - pd.to_timedelta(sold["back"] * 7, unit="D")).dt.date
sold = sold.rename(columns={"StockCode": "sku", "Quantity": "quantity"}).sort_values(["date", "sku"])
out.mkdir(parents=True, exist_ok=True)
sold[["date", "sku", "quantity"]].to_csv(out / "sales.csv", index=False)

recent = sold[sold["back"] < 8].groupby("sku")["quantity"].sum() / 8
stock = []
for sku in chosen:
    group = zlib.crc32(sku.encode()) % 4 + 1
    stock.append([sku, round(3 * recent.get(sku, 0)), round(price[sku] / 2, 2), 7 * group, 25, f"Supplier {'ABCD'[group - 1]}"])
pd.DataFrame(stock, columns=["sku", "on_hand", "unit_cost", "lead_time_days", "order_cost", "supplier"]).to_csv(out / "inventory.csv", index=False)
print(f"{len(chosen)} products, {weeks} weeks to {last.date()}, {len(sold)} rows")
