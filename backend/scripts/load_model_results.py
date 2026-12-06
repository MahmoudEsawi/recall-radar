"""
Load model evaluation results (data contract in backend/README.md).
Run from backend/: python -m scripts.load_model_results [--path FILE]
"""
import argparse
import sys
from pathlib import Path
from typing import Optional

import pandas as pd
from sqlalchemy.engine import Engine

from app.db.session import get_direct_engine
from scripts.load_common import (
    MODEL_RESULT_COLUMNS, MODEL_RESULT_OPTIONAL_COLUMNS, PROCESSED_DIR, LoadError, LoadReport,
    blank, clean_body_text, copy_upsert, guard_no_mock, iter_table, parse_iso_dates,
    print_db_size,
)

TEXT_COLUMNS = ["model_name", "model_version"]
MAX_TEXT = 100
RATE_COLUMNS = ["pr_auc", "roc_auc", "precision_at_k"]  # 0 to 1
NON_NEGATIVE_COLUMNS = ["false_alerts_per_month"]
FLOAT_COLUMNS = [*RATE_COLUMNS, *NON_NEGATIVE_COLUMNS, "median_lead_time_months"]
CONFLICT = ["model_name", "model_version", "k"]
DB_COLUMNS = [*TEXT_COLUMNS, "eval_start", "eval_end", "k", *FLOAT_COLUMNS, "notes", "source"]
DUPLICATE_REASON = "duplicate model_name + model_version + k in file (first row kept)"


def default_path() -> Path:
    return PROCESSED_DIR / "model_results.csv"


def prepare(frame: pd.DataFrame, report: LoadReport) -> pd.DataFrame:
    df = frame.rename(columns={**MODEL_RESULT_COLUMNS, **MODEL_RESULT_OPTIONAL_COLUMNS})

    text = {}
    for col in TEXT_COLUMNS:
        df = report.reject(df, blank(df[col]), f"missing {col}")
        text[col] = df[col].astype("string").str.strip()
        df = report.reject(df, text[col].str.len() > MAX_TEXT, f"{col} too long")

    dates = {}
    for col in ("eval_start", "eval_end"):
        dates[col] = parse_iso_dates(df[col])
        df = report.reject(df, dates[col].isna() & ~blank(df[col]), f"invalid {col}")
    start, end = (dates[col].loc[df.index] for col in ("eval_start", "eval_end"))
    df = report.reject(df, end < start, "eval_end before eval_start")

    k = pd.to_numeric(df["k"], errors="coerce")
    df = report.reject(df, ~blank(df["k"]) & (k.isna() | (k < 1) | (k % 1 != 0)), "invalid k")

    values = {}
    for col in FLOAT_COLUMNS:
        values[col] = pd.to_numeric(df[col], errors="coerce")
        out_of_range = pd.Series(False, index=df.index)
        if col in RATE_COLUMNS:
            out_of_range = (values[col] < 0) | (values[col] > 1)
        elif col in NON_NEGATIVE_COLUMNS:
            out_of_range = values[col] < 0
        df = report.reject(df, (values[col].isna() & ~blank(df[col])) | out_of_range, f"invalid {col}")

    idx = df.index
    out = pd.DataFrame({col: text[col].loc[idx].astype(object) for col in TEXT_COLUMNS}, index=idx)
    for col in ("eval_start", "eval_end"):
        out[col] = dates[col].loc[idx].dt.strftime("%Y-%m-%d")
    out["k"] = pd.to_numeric(df["k"], errors="coerce").astype("Int64")
    for col in FLOAT_COLUMNS:
        out[col] = values[col].loc[idx].astype(float)
    out["notes"] = clean_body_text(df["notes"]) if "notes" in df else None
    out["source"] = "nhtsa"

    return report.reject(out, out.duplicated(CONFLICT, keep="first"), DUPLICATE_REASON)


def load_model_results(engine: Engine, path: Path, rejects_out: Optional[Path] = None) -> LoadReport:
    path = Path(path)
    if not path.exists():
        raise LoadError(f"{path} not found")
    report = LoadReport("model_results", rejects_out)

    parts = list(iter_table(path, list(MODEL_RESULT_COLUMNS), chunksize=100_000,
                            optional=list(MODEL_RESULT_OPTIONAL_COLUMNS)))
    frame = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=list(MODEL_RESULT_COLUMNS))
    report.read = len(frame)
    results = prepare(frame, report)

    with engine.connect() as conn:
        with conn.begin():
            guard_no_mock(conn)
            if not results.empty:
                result = copy_upsert(conn, "model_results", DB_COLUMNS, results, conflict=CONFLICT)
                report.inserted, report.updated = result.inserted, result.updated
        report.print()
        with conn.begin():
            print_db_size(conn)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=None, help="model_results .csv (or .parquet)")
    parser.add_argument("--rejects-out", type=Path, default=None,
                        help="append rejected rows with their reason to this CSV")
    args = parser.parse_args()
    try:
        load_model_results(get_direct_engine(), args.path or default_path(), args.rejects_out)
    except LoadError as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
