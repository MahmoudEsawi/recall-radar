"""
Load model predictions (data contract in backend/README.md).
Only predictions for entities already in the DB are kept.
Run from backend/: python -m scripts.load_predictions [--path FILE]
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Tuple

import pandas as pd
from sqlalchemy.engine import Engine

from app.db.session import get_direct_engine
from scripts.load_common import (
    KEY_COLUMNS, PREDICTION_COLUMNS, PREDICTION_OPTIONAL_COLUMNS, PROCESSED_DIR, EntityIndex,
    LoadError, LoadReport, add_common_args, blank, copy_upsert, guard_no_mock, iter_table,
    normalize_keys, parse_first_of_month, print_db_size, start_run_dedupe,
)

RISK_CATEGORIES = {"CRITICAL", "HIGH", "MODERATE", "LOW"}
IMPACTS = {"critical": "Critical", "high": "High", "moderate": "Moderate", "low": "Low"}
FACTOR_FIELDS = ("factor", "detail", "impact")
MAX_MODEL_VERSION = 100

DB_COLUMNS = ["entity_fk", "month", "model_version", "risk_score", "risk_category",
              "predicted_recall_12m", "top_risk_factors", "source"]
CONFLICT = ["entity_fk", "month", "model_version"]
DUPLICATE_REASON = "duplicate key in file (first row kept)"


def default_path() -> Path:
    parquet = PROCESSED_DIR / "predictions.parquet"
    return parquet if parquet.exists() else PROCESSED_DIR / "predictions.csv"


def parse_risk_factors(value) -> Tuple[bool, Optional[str]]:
    """(valid, JSON text or None). Missing or empty lists are valid and stored as null."""
    if isinstance(value, str):
        if not value.strip():
            return True, None
        try:
            value = json.loads(value)
        except ValueError:
            return False, None
    elif hasattr(value, "tolist"):  # list column read from parquet
        value = value.tolist()
    elif value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return True, None

    if not isinstance(value, list):
        return False, None
    factors = []
    for item in value:
        if not isinstance(item, dict) or not all(isinstance(item.get(f), str) and item[f].strip()
                                                 for f in FACTOR_FIELDS):
            return False, None
        impact = IMPACTS.get(item["impact"].strip().lower())
        if impact is None:
            return False, None
        factors.append({"factor": item["factor"].strip(), "detail": item["detail"].strip(), "impact": impact})
    return True, (json.dumps(factors) if factors else None)


def prepare(chunk: pd.DataFrame, report: LoadReport, index: EntityIndex) -> pd.DataFrame:
    df = chunk.rename(columns={**PREDICTION_COLUMNS, **PREDICTION_OPTIONAL_COLUMNS})
    df = normalize_keys(df, report, "system")
    df, month = parse_first_of_month(df, report)

    score = pd.to_numeric(df["risk_score"], errors="coerce")
    df = report.reject(df, score.isna() | (score < 0) | (score > 1), "invalid risk_score")

    category = df["risk_category"].astype("string").str.strip().str.upper()
    df = report.reject(df, ~category.isin(RISK_CATEGORIES).fillna(False), "invalid risk_category")

    predicted = pd.to_numeric(df["predicted_recall_12m"], errors="coerce")
    df = report.reject(df, ~predicted.isin([0, 1]), "invalid predicted_recall_12m")

    version = df["model_version"].astype("string").str.strip()
    df = report.reject(df, blank(df["model_version"]), "missing model_version")
    df = report.reject(df, version.str.len() > MAX_MODEL_VERSION, "model_version too long")

    if "top_risk_factors" in df:
        parsed = df["top_risk_factors"].map(parse_risk_factors)
        df = report.reject(df, ~parsed.str[0].astype(bool), "invalid top_risk_factors")
        factors = parsed.loc[df.index].str[1]
    else:
        factors = pd.Series(None, index=df.index, dtype=object)

    entity_fk = index.lookup(df)
    df = report.reject(df, entity_fk.isna(), "no matching entity")

    out = pd.DataFrame({
        "entity_fk": entity_fk.loc[df.index].astype("int64"),
        "month": month.loc[df.index].dt.date,
        "model_version": version.loc[df.index].astype(object),
        "risk_score": pd.to_numeric(df["risk_score"]).astype(float),
        "risk_category": category.loc[df.index].astype(object),
        "predicted_recall_12m": pd.to_numeric(df["predicted_recall_12m"]).astype(int).astype(bool),
        "top_risk_factors": factors.loc[df.index].astype(object),
        "source": "nhtsa",
    }, index=df.index)

    dup = out.duplicated(CONFLICT, keep="first")
    return report.reject(out, dup, DUPLICATE_REASON)


def load_predictions(engine: Engine, path: Path, chunksize: int = 50_000,
                     rejects_out: Optional[Path] = None) -> LoadReport:
    path = Path(path)
    if not path.exists():
        raise LoadError(f"{path} not found")
    report = LoadReport("predictions", rejects_out)
    entities, versions = set(), set()

    with engine.connect() as conn:
        with conn.begin():
            guard_no_mock(conn)
            index = EntityIndex.load(conn)
            start_run_dedupe(conn, "predictions", CONFLICT)
        if not len(index):
            raise LoadError("No entities in the DB. Run load_features first.")

        for chunk in iter_table(path, list(PREDICTION_COLUMNS), chunksize,
                                optional=list(PREDICTION_OPTIONAL_COLUMNS)):
            report.read += len(chunk)
            df = prepare(chunk, report, index)
            if df.empty:
                continue
            with conn.begin():
                result = copy_upsert(conn, "predictions", DB_COLUMNS, df,
                                     conflict=CONFLICT, run_dedupe=True)
            report.inserted += result.inserted
            report.updated += result.updated
            report.count_rejected(DUPLICATE_REASON, result.duplicates)
            entities.update(df["entity_fk"].unique().tolist())
            versions.update(df["model_version"].unique().tolist())

        report.notes.append(f"entities with predictions: {len(entities):,} of {len(index):,}")
        report.notes.append(f"model versions: {', '.join(sorted(versions)) or 'none'}")
        report.print()
        with conn.begin():
            print_db_size(conn)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=None, help="predictions .parquet or .csv")
    add_common_args(parser, chunksize=50_000)
    args = parser.parse_args()
    try:
        load_predictions(get_direct_engine(), args.path or default_path(), args.chunksize, args.rejects_out)
    except LoadError as exc:
        sys.exit(f"Error: {exc}")


if __name__ == "__main__":
    main()
