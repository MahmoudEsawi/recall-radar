"""Build RecallRadar's monthly training table from raw NHTSA ZIP files.

Run from the repository root:
    python ml/src/build_training_dataset.py --coverage-end YYYY-MM-DD

The prediction is made at month end; the target is a matching recall in
the following 1-365 days. Recent rows without complete follow-up are kept
in monthly_features.parquet, but excluded from training_dataset.parquet.

--coverage-end must be the verified last date covered by the recall file.
If omitted, the latest valid recall date is used as a conservative PROXY
and recorded as an assumption in training_dataset_report.json. Confirm
that assumption before presenting model results.

Only counts/trends/safety features are built here. Text features and model
training are separate steps. Existing ETL outputs are never overwritten.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import poisson

ROOT = Path(__file__).resolve().parents[2]
KEYS = ["make", "model", "model_year", "system"]
SAFETY = ["fire", "crash", "injury", "death"]
MISSING = {"", "NAN", "NONE", "NULL", "UNKNOWN"}
COMPLAINT_FIELDS = {0: "cmplid", 3: "make", 4: "model", 5: "model_year",
                    6: "crash", 8: "fire", 9: "injury", 10: "death",
                    11: "system", 15: "date"}
RECALL_FIELDS = {1: "campaign", 2: "make", 3: "model", 4: "model_year",
                 6: "system", 15: "date"}
FEATURES = ["complaints", "mean_3m", "mean_6m", "mean_12m",
            "total_so_far", "change_3m", "ratio_3_vs_12", "expected",
            "spike_ratio", "poisson_p", "slope12", "rel_slope12", "spike_flag"]
FEATURES += [f"{flag}_{window}m" for flag in SAFETY for window in (3, 12)]


def normalize_keys(frame: pd.DataFrame) -> pd.DataFrame:
    """Match backend normalization, retaining component punctuation."""
    frame = frame.copy()
    for col in ("make", "model", "system"):
        frame[col] = (frame[col].fillna("").astype(str).str.strip().str.upper()
                      .str.replace(r"\s+", " ", regex=True))
    frame["system"] = frame["system"].str.split(":").str[0].str.strip()
    year = frame["model_year"].fillna("").astype(str).str.strip()
    valid_year = year.str.fullmatch(r"\d{4}(?:\.0)?")
    frame["model_year"] = pd.to_numeric(year.where(valid_year), errors="coerce")
    valid = frame["model_year"].between(1950, pd.Timestamp.today().year + 2)
    for col in ("make", "model", "system"):
        valid &= ~frame[col].isin(MISSING)
    frame = frame.loc[valid].copy()
    frame["model_year"] = frame["model_year"].astype("int32")
    return frame


def read_raw(path: Path, fields: dict, chunksize: int = 100_000):
    """Read only required positional columns; malformed rows raise errors."""
    return pd.read_csv(path, sep="\t", header=None, usecols=list(fields),
                       names=None, encoding="latin1", dtype=str, quoting=3,
                       chunksize=chunksize)


def load_recalls(path: Path) -> tuple[pd.DataFrame, dict]:
    pieces, read = [], 0
    for chunk in read_raw(path, RECALL_FIELDS):
        read += len(chunk)
        chunk = normalize_keys(chunk.rename(columns=RECALL_FIELDS))
        chunk["recall_date"] = pd.to_datetime(chunk["date"], format="%Y%m%d", errors="coerce")
        valid = chunk["recall_date"].between("2010-01-01", pd.Timestamp.today().normalize())
        pieces.append(chunk.loc[valid, KEYS + ["campaign", "recall_date"]])
    result = pd.concat(pieces, ignore_index=True).drop_duplicates()
    if result.empty:
        raise ValueError("No valid recall dates/keys in the recall file.")
    return result, {"raw_recall_rows": read, "unique_valid_recall_rows": len(result)}


def load_monthly_counts(path: Path, start: pd.Timestamp) -> tuple[pd.DataFrame, dict]:
    """Count DATEA complaints in chunks; duplicate IDs are counted once."""
    pieces, seen, read, used, duplicate_ids = [], set(), 0, 0, 0
    latest = pd.NaT
    for number, chunk in enumerate(read_raw(path, COMPLAINT_FIELDS), 1):
        read += len(chunk)
        chunk = chunk.rename(columns=COMPLAINT_FIELDS)
        chunk["date"] = pd.to_datetime(chunk["date"], format="%Y%m%d", errors="coerce")
        valid = chunk["date"].between(start, pd.Timestamp.today().normalize())
        chunk = normalize_keys(chunk.loc[valid])
        chunk = chunk.loc[chunk["cmplid"].notna()].copy()
        duplicate = chunk["cmplid"].duplicated() | chunk["cmplid"].isin(seen)
        duplicate_ids += int(duplicate.sum())
        chunk = chunk.loc[~duplicate].copy()
        seen.update(chunk["cmplid"])
        if chunk.empty:
            continue
        used += len(chunk)
        date_max = chunk["date"].max()
        latest = date_max if pd.isna(latest) else max(latest, date_max)
        chunk["month"] = chunk["date"].dt.to_period("M").dt.to_timestamp()
        for flag in ("fire", "crash"):
            chunk[flag] = chunk[flag].fillna("").str.strip().str.upper().eq("Y").astype(int)
        for flag in ("injury", "death"):
            chunk[flag] = pd.to_numeric(chunk[flag], errors="coerce").fillna(0).gt(0).astype(int)
        chunk["complaints"] = 1
        pieces.append(chunk.groupby(KEYS + ["month"], observed=True)[["complaints", *SAFETY]].sum())
        print(f"Read {read:,} complaint rows", flush=True)
    if not pieces:
        raise ValueError("No usable complaints found.")
    counts = pd.concat(pieces).groupby(level=list(range(5))).sum().reset_index()
    # Skip the source's newest month even if the local calendar is later.
    end = (latest.to_period("M") - 1).to_timestamp()
    counts = counts.loc[counts["month"] <= end].copy()
    return counts, {"raw_complaint_rows": read, "valid_unique_complaints": used,
                    "duplicate_complaint_ids_removed": duplicate_ids,
                    "latest_complaint_date": str(latest.date()),
                    "last_complete_month": str(end.date())}


def build_features(counts: pd.DataFrame, min_complaints: int = 20) -> pd.DataFrame:
    """A group becomes eligible only after its cumulative count reaches the minimum."""
    if min_complaints < 1:
        raise ValueError("min_complaints must be positive.")
    totals = counts.groupby(KEYS, observed=True)["complaints"].sum()
    # This prefilter only saves memory: rows ALSO require the historical
    # cumulative threshold below, so future totals cannot admit earlier rows.
    keys = totals.loc[totals >= min_complaints].reset_index()[KEYS]
    if keys.empty:
        raise ValueError("No group reaches the minimum complaint count.")
    keys["group_id"] = np.arange(len(keys))
    counts = counts.merge(keys, on=KEYS, validate="many_to_one")
    months = pd.date_range(counts["month"].min(), counts["month"].max(), freq="MS")
    index = pd.MultiIndex.from_product([keys["group_id"], months], names=["group_id", "month"])
    grid = (counts.set_index(["group_id", "month"])[["complaints", *SAFETY]]
            .reindex(index, fill_value=0).reset_index())
    groups = grid.groupby("group_id", sort=False)
    def rolling(column, window, operation="mean", minimum=1):
        return groups[column].transform(lambda values: getattr(
            values.rolling(window, min_periods=minimum), operation)())
    for window in (3, 6, 12):
        grid[f"mean_{window}m"] = rolling("complaints", window)
    grid["total_so_far"] = groups["complaints"].cumsum()
    grid["change_3m"] = grid["complaints"] - groups["complaints"].shift(3).fillna(0)
    grid["ratio_3_vs_12"] = grid["mean_3m"] / grid["mean_12m"].clip(lower=0.5)
    grid["previous"] = groups["complaints"].shift(1)
    grid["expected"] = rolling("previous", 12, minimum=12).clip(lower=0.5)
    grid["spike_ratio"] = grid["complaints"] / grid["expected"]
    grid["poisson_p"] = poisson.sf(grid["complaints"] - 1, grid["expected"])
    weights = np.arange(12) - 5.5
    grid["slope12"] = sum(weights[k] * groups["complaints"].shift(11-k) for k in range(12)) / (weights ** 2).sum()
    grid["rel_slope12"] = grid["slope12"] / grid["mean_12m"].clip(lower=1)
    grid["spike_flag"] = ((grid["poisson_p"] < 0.001) & (grid["complaints"] >= 5)).astype("int8")
    for flag in SAFETY:
        for window in (3, 12):
            grid[f"{flag}_{window}m"] = rolling(flag, window, "sum")
    # Eligibility is decided independently at each month using the past.
    grid = grid.loc[grid["total_so_far"] >= min_complaints].copy()
    grid = grid.merge(keys, on="group_id", validate="many_to_one")
    return grid[KEYS + ["month"] + FEATURES].reset_index(drop=True)


def add_labels(features: pd.DataFrame, recalls: pd.DataFrame,
               coverage_end: pd.Timestamp) -> pd.DataFrame:
    """Compute group-month labels from recall dates, never from complaint labels."""
    result = features.copy().reset_index(drop=True)
    result["as_of_date"] = result["month"] + pd.offsets.MonthEnd(0)
    result["horizon_end"] = result["as_of_date"] + pd.Timedelta(days=365)
    result = result.loc[result["horizon_end"] <= coverage_end].reset_index(drop=True)
    target = np.zeros(len(result), dtype="int8")
    dates_out = np.full(len(result), np.datetime64("NaT", "ns"), dtype="datetime64[ns]")
    lookup = {key: np.sort(group["recall_date"].unique().astype("datetime64[ns]"))
              for key, group in recalls.loc[recalls["recall_date"] <= coverage_end].groupby(KEYS)}
    for key, positions in result.groupby(KEYS, sort=False).indices.items():
        dates = lookup.get(key)
        if dates is None:
            continue
        now = result.loc[positions, "as_of_date"].to_numpy(dtype="datetime64[ns]")
        end = result.loc[positions, "horizon_end"].to_numpy(dtype="datetime64[ns]")
        next_pos = np.searchsorted(dates, now, side="right")
        valid = next_pos < len(dates)
        idx = positions[valid]
        next_dates = dates[next_pos[valid]]
        hit = next_dates <= end[valid]
        target[idx[hit]] = 1
        dates_out[idx[hit]] = next_dates[hit]
    result["recall_next_12m"] = target
    result["next_recall_date"] = pd.to_datetime(dates_out)
    return result


def validate(features, training, min_complaints):
    if training.empty:
        raise ValueError("No fully observed training rows. Check dates and minimum count.")
    assert not features.duplicated(KEYS + ["month"]).any(), "Duplicate group-month keys"
    assert features[KEYS + ["month"]].notna().all().all(), "Missing group-month keys"
    assert features["month"].dt.day.eq(1).all(), "Months must start on day 1"
    assert features["total_so_far"].ge(min_complaints).all(), "Eligibility uses future counts"
    assert features["complaints"].ge(0).all(), "Negative complaint counts"
    assert not np.isinf(features[FEATURES].to_numpy(dtype=float)).any(), "Infinite features"
    assert training["recall_next_12m"].isin([0, 1]).all(), "Invalid target"
    positive = training["recall_next_12m"].eq(1)
    days = (training.loc[positive, "next_recall_date"] - training.loc[positive, "as_of_date"]).dt.days
    assert days.between(1, 365).all(), "Positive outside the 1-365 day window"
    assert training.loc[~positive, "next_recall_date"].isna().all()


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data" / "processed")
    parser.add_argument("--start", default="2010-01-01")
    parser.add_argument("--coverage-end", help="Verified final date covered by the recall snapshot")
    parser.add_argument("--min-complaints", type=int, default=20)
    parser.add_argument("--overwrite", action="store_true", help="Replace this builder's three output files")
    args = parser.parse_args()
    paths = [args.output_dir / name for name in ("monthly_features.parquet", "training_dataset.parquet", "training_dataset_report.json")]
    if not args.overwrite and any(path.exists() for path in paths):
        parser.error("Output already exists. Choose a new --output-dir or explicitly use --overwrite.")
    start = pd.Timestamp(args.start)
    if start.day != 1 or start < pd.Timestamp("2010-01-01"):
        parser.error("--start must be a first-of-month date on or after 2010-01-01.")
    recalls, report = load_recalls(args.raw_dir / "FLAT_RCL_POST_2010.zip")
    coverage = pd.Timestamp(args.coverage_end) if args.coverage_end else recalls["recall_date"].max()
    if coverage > pd.Timestamp.today().normalize():
        parser.error("--coverage-end cannot be in the future.")
    report["coverage_end"] = str(coverage.date())
    report["coverage_end_basis"] = "user supplied" if args.coverage_end else "latest recall date proxy; confirm snapshot coverage"
    if not args.coverage_end:
        print("Coverage assumption: using latest valid recall date; confirm snapshot coverage before model evaluation.", flush=True)
    counts, complaint_report = load_monthly_counts(args.raw_dir / "FLAT_CMPL.zip", start)
    print("Building monthly features...", flush=True)
    features = build_features(counts, args.min_complaints)
    print("Matching monthly recall labels...", flush=True)
    training = add_labels(features, recalls, coverage)
    validate(features, training, args.min_complaints)
    report.update(complaint_report)
    report.update({"feature_rows": len(features), "training_rows": len(training),
                   "groups": len(features[KEYS].drop_duplicates()),
                   "training_start": str(training["month"].min().date()),
                   "training_end": str(training["month"].max().date()),
                   "positive_rows": int(training["recall_next_12m"].sum()),
                   "positive_rate": float(training["recall_next_12m"].mean()),
                   "horizon_days": 365, "minimum_historical_complaints": args.min_complaints,
                   "feature_columns": FEATURES,
                   "never_use_as_features": ["as_of_date", "horizon_end", "next_recall_date", "recall_next_12m"],
                   "missing_feature_values": {c: int(features[c].isna().sum()) for c in FEATURES},
                   "notes": ["Predictions are at month end; this month's features are available then.",
                             "NaN trend/spike values denote insufficient historical months; impute within training only.",
                             "Group eligibility uses cumulative complaints by each month, not future totals.",
                             "Safety counts are complaints reporting the event, not numbers of people.",
                             "No text features, model training, or historical record-revision correction included."]})
    args.output_dir.mkdir(parents=True, exist_ok=True)
    features.to_parquet(paths[0], index=False)
    training.to_parquet(paths[1], index=False)
    paths[2].write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("groups", "feature_rows", "training_rows", "training_start", "training_end", "positive_rows", "positive_rate")}, indent=2))
    print(f"Validated and saved output in {args.output_dir.resolve()}", flush=True)


if __name__ == "__main__":
    main()
