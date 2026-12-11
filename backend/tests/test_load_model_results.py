import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ModelResult
from scripts.load_common import MODEL_RESULT_COLUMNS, LoadError
from scripts.load_model_results import load_model_results
from scripts.seed_mock import seed_mock


def _row(name="xgb", version="v1", start="2022-01-01", end="2023-12-01", pr_auc="0.42", roc_auc="0.81",
         precision="0.6", k="50", false_alerts="3.5", lead_time="7", notes="holdout 2022-2023"):
    return {"model_name": name, "model_version": version, "eval_start": start, "eval_end": end,
            "pr_auc": pr_auc, "roc_auc": roc_auc, "precision_at_k": precision, "k": k,
            "false_alerts_per_month": false_alerts, "median_lead_time_months": lead_time, "notes": notes}


def sample_frame() -> pd.DataFrame:
    """3 valid rows (one with k and metrics empty), then one row per rejection reason."""
    rows = [
        _row(),
        _row(k="100", precision="0.5"),
        _row(name="spike_baseline", version="v0", k="", precision="", lead_time="", notes=""),
    ]
    rows.append(dict(rows[0]))
    rows += [
        _row(name=" "),
        _row(version=""),
        _row(start="2022-13-01"),
        _row(start="2024-01-01"),
        _row(k="0"),
        _row(k="2.5"),
        _row(pr_auc="1.2"),
        _row(roc_auc="abc"),
        _row(false_alerts="-1"),
    ]
    frame = pd.DataFrame(rows)
    assert list(frame.columns) == [*MODEL_RESULT_COLUMNS, "notes"]
    return frame


EXPECTED_REJECTED = {
    "missing model_name": 1,
    "missing model_version": 1,
    "invalid eval_start": 1,
    "eval_end before eval_start": 1,
    "invalid k": 2,
    "invalid pr_auc": 1,
    "invalid roc_auc": 1,
    "invalid false_alerts_per_month": 1,
    "duplicate model_name + model_version + k in file (first row kept)": 1,
}


@pytest.fixture
def sample_dir():
    """Generated sample files, outside the repo and deleted afterwards."""
    with tempfile.TemporaryDirectory(prefix="rr_sample_") as tmp:
        tmp = Path(tmp)
        frame = sample_frame()
        frame.to_csv(tmp / "model_results.csv", index=False)
        frame.drop(columns="notes").to_csv(tmp / "model_results_no_notes.csv", index=False)
        yield tmp


def _results(engine):
    with Session(engine) as s:
        return s.scalars(select(ModelResult).order_by(ModelResult.model_name, ModelResult.k)).all()


def test_load_model_results_is_idempotent(db, sample_dir):
    first = load_model_results(db, sample_dir / "model_results.csv")
    assert first.read == 3 + 1 + 9
    assert (first.inserted, first.updated) == (3, 0)
    assert dict(first.rejected) == EXPECTED_REJECTED

    baseline, k50, k100 = _results(db)
    assert (k50.model_name, k50.model_version, k50.k, k50.pr_auc, k50.precision_at_k) == ("xgb", "v1", 50, 0.42, 0.6)
    assert (k50.eval_start, k50.eval_end) == (date(2022, 1, 1), date(2023, 12, 1))
    assert (k50.notes, k50.source) == ("holdout 2022-2023", "nhtsa")
    assert k100.k == 100
    assert (baseline.k, baseline.precision_at_k, baseline.median_lead_time_months, baseline.notes) == (None, None, None, None)

    again = load_model_results(db, sample_dir / "model_results.csv")
    assert (again.inserted, again.updated) == (0, 3)  # null k matches on rerun
    assert len(_results(db)) == 3


def test_load_model_results_without_notes_column(db, sample_dir):
    report = load_model_results(db, sample_dir / "model_results_no_notes.csv")
    assert report.inserted == 3
    assert all(r.notes is None for r in _results(db))


def test_load_model_results_refuses_while_mock_loaded(db, sample_dir):
    seed_mock(db)
    with pytest.raises(LoadError, match="Mock data is loaded"):
        load_model_results(db, sample_dir / "model_results.csv")
