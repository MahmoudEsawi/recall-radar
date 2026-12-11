import json
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Prediction
from scripts.load_common import PREDICTION_COLUMNS, LoadError
from scripts.load_features import load_features
from scripts.load_predictions import load_predictions, parse_risk_factors
from scripts.seed_mock import seed_mock

GROUPS = [("FORD", "EXPLORER", "2016", "SUSPENSION"), ("HONDA", "CR-V", "2017", "AIR BAGS")]
MONTHS = ["2018-01-01", "2018-02-01", "2018-03-01"]
FACTORS = json.dumps([{"factor": "Spike", "detail": "3x expected", "impact": "high"}])


def _features() -> pd.DataFrame:
    rows = [{"make": g[0], "model": g[1], "model_year": g[2], "system": g[3], "month": m,
             "complaints": 2, "expected": None, "spike_ratio": None, "poisson_p": None,
             "slope12": None, "rel_slope12": None, "spike_flag": 0}
            for g in GROUPS for m in MONTHS]
    return pd.DataFrame(rows)


def _row(make, model, year, system, month, score="0.8", category="high", predicted="1",
         version="xgb-v1", factors=FACTORS):
    return {"make": make, "model": model, "model_year": year, "system": system, "month": month,
            "risk_score": score, "risk_category": category, "predicted_recall_12m": predicted,
            "model_version": version, "top_risk_factors": factors}


def sample_frame() -> pd.DataFrame:
    """2 groups x 3 months, one row without factors, then one row per rejection reason."""
    rows = [_row(" ford ", "Explorer", "2016.0", "SUSPENSION:REAR", m) for m in MONTHS]
    rows += [_row(*GROUPS[1], m, score="0.1", category="LOW", predicted="0", factors="") for m in MONTHS]
    rows.append(dict(rows[-1]))
    rows += [
        _row("TESLA", "MODEL 3", "2020", "BRAKES", MONTHS[0]),
        _row(None, "EXPLORER", "2016", "SUSPENSION", MONTHS[0]),
        _row(*GROUPS[0], "2018-01-15"),
        _row(*GROUPS[0], MONTHS[0], score="1.5"),
        _row(*GROUPS[0], MONTHS[0], score=""),
        _row(*GROUPS[0], MONTHS[0], category="SEVERE"),
        _row(*GROUPS[0], MONTHS[0], predicted="2"),
        _row(*GROUPS[0], MONTHS[0], version=" "),
        _row(*GROUPS[0], MONTHS[0], factors="not json"),
        _row(*GROUPS[0], MONTHS[0], factors=json.dumps([{"factor": "x", "detail": "y", "impact": "huge"}])),
    ]
    frame = pd.DataFrame(rows)
    assert list(frame.columns) == [*PREDICTION_COLUMNS, "top_risk_factors"]
    return frame


EXPECTED_REJECTED = {
    "no matching entity": 1,
    "missing make": 1,
    "month not first of month": 1,
    "invalid risk_score": 2,
    "invalid risk_category": 1,
    "invalid predicted_recall_12m": 1,
    "missing model_version": 1,
    "invalid top_risk_factors": 2,
    "duplicate key in file (first row kept)": 1,
}


@pytest.fixture
def sample_dir():
    """Generated sample files, outside the repo and deleted afterwards."""
    with tempfile.TemporaryDirectory(prefix="rr_sample_") as tmp:
        tmp = Path(tmp)
        _features().to_csv(tmp / "monthly_features.csv", index=False)
        frame = sample_frame()
        frame.to_parquet(tmp / "predictions.parquet", index=False)
        frame.to_csv(tmp / "predictions.csv", index=False)
        frame.drop(columns="top_risk_factors").to_csv(tmp / "predictions_no_factors.csv", index=False)
        yield tmp


def _predictions(engine):
    with Session(engine) as s:
        return s.execute(select(Prediction).order_by(Prediction.risk_score.desc(), Prediction.month)).scalars().all()


def test_load_predictions_parquet_then_csv_is_idempotent(db, sample_dir):
    load_features(db, sample_dir / "monthly_features.csv")

    first = load_predictions(db, sample_dir / "predictions.parquet")
    assert first.read == 6 + 1 + 10
    assert first.inserted == 6 and first.updated == 0
    assert dict(first.rejected) == EXPECTED_REJECTED

    rows = _predictions(db)
    assert len(rows) == 6
    top = rows[0]
    assert (top.risk_score, top.risk_category, top.predicted_recall_12m, top.model_version,
            top.source) == (0.8, "HIGH", True, "xgb-v1", "nhtsa")
    assert top.top_risk_factors == [{"factor": "Spike", "detail": "3x expected", "impact": "High"}]
    assert rows[-1].risk_category == "LOW" and rows[-1].predicted_recall_12m is False
    assert rows[-1].top_risk_factors is None

    for path, chunksize in (("predictions.parquet", 6), ("predictions.csv", 50_000)):
        again = load_predictions(db, sample_dir / path, chunksize=chunksize)
        assert (again.inserted, again.updated) == (0, 6)
        assert dict(again.rejected) == EXPECTED_REJECTED  # duplicate spans two chunks at chunksize 6
    assert len(_predictions(db)) == 6


def test_load_predictions_without_factors_column(db, sample_dir):
    load_features(db, sample_dir / "monthly_features.csv")
    report = load_predictions(db, sample_dir / "predictions_no_factors.csv")
    assert report.inserted == 6
    assert "invalid top_risk_factors" not in report.rejected
    assert all(p.top_risk_factors is None for p in _predictions(db))


def test_load_predictions_needs_entities(db, sample_dir):
    with pytest.raises(LoadError, match="No entities"):
        load_predictions(db, sample_dir / "predictions.csv")


def test_load_predictions_refuses_while_mock_loaded(db, sample_dir):
    seed_mock(db)
    with pytest.raises(LoadError, match="Mock data is loaded"):
        load_predictions(db, sample_dir / "predictions.csv")


@pytest.mark.parametrize("value, expected", [
    (None, (True, None)),
    ("", (True, None)),
    ("[]", (True, None)),
    (np.array([{"factor": "a", "detail": "b", "impact": "LOW"}]),
     (True, '[{"factor": "a", "detail": "b", "impact": "Low"}]')),
    ('{"factor": "a"}', (False, None)),
    ('[{"factor": "a", "detail": "", "impact": "High"}]', (False, None)),
])
def test_parse_risk_factors(value, expected):
    assert parse_risk_factors(value) == expected
