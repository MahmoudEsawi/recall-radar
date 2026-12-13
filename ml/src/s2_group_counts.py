import pandas as pd

ZIP_PATH = "FLAT_CMPL.zip"
OUTPUT = "group_monthly_counts.parquet"
START = "2015-01-01"
MIN_TOTAL = 100
KEYS = ["MAKETXT", "MODELTXT", "MODEL_YEAR", "SYSTEM"]
MISSING = ["", "NAN", "NONE", "NULL", "UNKNOWN"]
MIN_YEAR = 1950
MAX_YEAR = pd.Timestamp.today().year + 2
SYSTEM_MAP = {  # NHTSA uses old and new names for the same system
    "ENGINE AND ENGINE COOLING": "ENGINE",
    "FUEL SYSTEM, GASOLINE": "FUEL/PROPULSION SYSTEM",
    "FUEL SYSTEM, DIESEL": "FUEL/PROPULSION SYSTEM",
    "FUEL SYSTEM, OTHER": "FUEL/PROPULSION SYSTEM",
    "HYBRID PROPULSION SYSTEM": "FUEL/PROPULSION SYSTEM",
    "VISIBILITY": "VISIBILITY/WIPER",
}


def unify_system(s):
    s = s.replace(SYSTEM_MAP)
    s = s.mask(s.str.startswith("SERVICE BRAKES"), "SERVICE BRAKES")
    s = s.mask(s.str.startswith("FUEL SYSTEM"), "FUEL/PROPULSION SYSTEM")
    return s


pd.set_option("display.max_columns", None)
pd.set_option("display.width", 250)

COLUMNS = {
    0: "CMPLID",
    3: "MAKETXT",
    4: "MODELTXT",
    5: "YEARTXT",
    11: "COMPDESC",
    15: "DATEA",
}

df = pd.read_csv(
    ZIP_PATH,
    sep="\t",
    header=None,
    usecols=list(COLUMNS.keys()),
    encoding="latin-1",
    quoting=3,
    on_bad_lines="skip",
    dtype=str,
)
df = df.rename(columns=COLUMNS)
print("Rows loaded:", len(df))

df["DATEA"] = pd.to_datetime(df["DATEA"], format="%Y%m%d", errors="coerce")

last_added = df["DATEA"].max()
end_month = (last_added.to_period("M") - 1).to_timestamp()
print("Last DATEA:", last_added.date())
print("Counting from", START, "to", end_month.date(), "(current month skipped: incomplete)")

for col in ["MAKETXT", "MODELTXT", "COMPDESC"]:
    df[col] = df[col].fillna("").str.strip().str.upper()
df["SYSTEM"] = unify_system(df["COMPDESC"].str.split(":").str[0].str.strip())

year_text = df["YEARTXT"].fillna("").str.strip()
df["MODEL_YEAR"] = pd.to_numeric(year_text.where(year_text.str.fullmatch(r"\d{4}")), errors="coerce")

keep = (
    df["DATEA"].notna()
    & (df["DATEA"] >= START)
    & (df["DATEA"] < end_month + pd.offsets.MonthBegin(1))
    & df["MODEL_YEAR"].between(MIN_YEAR, MAX_YEAR)
    & ~df["MAKETXT"].isin(MISSING)
    & ~df["MODELTXT"].isin(MISSING)
    & ~df["SYSTEM"].isin(MISSING)
)
df = df[keep].copy()
df["MODEL_YEAR"] = df["MODEL_YEAR"].astype(int)
print("Complaints used:", len(df))

df["month"] = df["DATEA"].dt.to_period("M").dt.to_timestamp()
counts = df.groupby(KEYS + ["month"]).size().rename("n").reset_index()

totals = counts.groupby(KEYS)["n"].sum().rename("total").reset_index()
eligible = totals[totals["total"] >= MIN_TOTAL][KEYS]
print("All groups:", len(totals))
print(f"Groups with at least {MIN_TOTAL} complaints:", len(eligible))

counts_e = counts.merge(eligible, on=KEYS)
share = counts_e["n"].sum() / counts["n"].sum()
print(f"Share of complaints covered by these groups: {share:.1%}")

pivot = counts_e.pivot_table(index=KEYS, columns="month", values="n", aggfunc="sum", fill_value=0)
all_months = pd.date_range(START, end_month, freq="MS")
pivot = pivot.reindex(columns=all_months, fill_value=0)
pivot.columns.name = "month"

active = (pivot > 0).sum(axis=1)
print("Months in the window:", len(all_months))
print("Groups active in at least 24 months:", (active >= 24).sum())
print("Groups active in at least 60 months:", (active >= 60).sum())

long = pivot.stack().rename("complaints").reset_index()
long["complaints"] = long["complaints"].astype(int)
long.to_parquet(OUTPUT, index=False)
print("Saved", OUTPUT, "with", len(long), "rows")

top = totals.merge(eligible, on=KEYS).sort_values("total", ascending=False).head(15)
print("\nTop 15 groups:")
print(top.to_string(index=False))
