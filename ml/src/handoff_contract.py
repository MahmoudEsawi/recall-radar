"""the backend's exact export schema and month-end evaluation conventions."""
import numpy as np
import pandas as pd
from sklearn.metrics import auc, precision_recall_curve, roc_auc_score

from build_training_dataset import KEYS

PREDICTION_COLUMNS = KEYS + ["month", "risk_score", "risk_category", "predicted_recall_12m", "model_version"]
RESULT_COLUMNS = ["model_name", "model_version", "eval_start", "eval_end", "pr_auc", "roc_auc",
                  "precision_at_k", "k", "false_alerts_per_month", "median_lead_time_months"]


def complaint_count_scores(counts):
    """Monotonic count/(1+count) ranking scores, NOT recall probabilities.

    This keeps count ranks and ties unchanged while allowing reuse of the
    bounded-score metric implementation. Never export these as risk_score.
    """
    counts = np.asarray(counts, dtype=float)
    if counts.ndim != 1 or not np.isfinite(counts).all() or (counts < 0).any() or (counts % 1 != 0).any():
        raise ValueError("Complaint counts must be finite nonnegative integers")
    return counts / (1 + counts)


def categories(scores):
    scores = np.asarray(scores, dtype=float)
    if not np.isfinite(scores).all() or not ((scores >= 0) & (scores <= 1)).all():
        raise ValueError("Scores must be finite probabilities between zero and one")
    return np.select([scores >= .8, scores >= .6, scores >= .4], ["CRITICAL", "HIGH", "MODERATE"], default="LOW")


def timeline(frame):
    """Purged base-training, calibration, threshold-validation and test periods."""
    fit = frame.loc[frame.horizon_end < "2019-01-01"].copy()
    calibration = frame.loc[(frame.month >= "2019-01-01") & (frame.horizon_end < "2021-01-01")].copy()
    validation = frame.loc[(frame.month >= "2021-01-01") & (frame.horizon_end < "2023-01-01")].copy()
    test = frame.loc[frame.month >= "2023-01-01"].copy()
    for part in (fit, calibration, validation, test):
        if part.empty or part.recall_next_12m.nunique() != 2:
            raise ValueError("Each timeline partition must contain both classes")
    for before, after in ((fit, calibration), (calibration, validation), (validation, test)):
        if before.horizon_end.max() >= after.month.min():
            raise ValueError("Label horizon overlaps the next partition")
    return fit, calibration, validation, test


def contract_metrics(frame, scores, threshold, k=50):
    if not isinstance(k, int) or k < 1:
        raise ValueError("k must be a positive integer")
    scores = np.asarray(scores, dtype=float)
    categories(scores)  # Reject invalid/nonfinite values before calculating metrics.
    if len(scores) != len(frame) or len(frame) == 0:
        raise ValueError("Scores and evaluation rows must have the same nonzero length")
    if not np.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be between zero and one")
    if frame.duplicated(KEYS + ["month"]).any():
        raise ValueError("Duplicate group-month evaluation rows")
    scored = frame.copy().reset_index(drop=True)
    scored["score"] = scores
    y = scored.recall_next_12m.to_numpy()
    flagged = scores >= threshold
    # Stable key-based tie breaking makes monthly top-k reproducible across row order.
    ranked = scored.sort_values(["month", "score", *KEYS], ascending=[True, False, True, True, True, True], kind="stable")
    top = ranked.groupby("month", sort=True).head(k)
    months = pd.date_range(scored.month.min(), scored.month.max(), freq="MS")
    if top.groupby("month").size().reindex(months, fill_value=0).min() < k:
        raise ValueError("Not enough groups to evaluate requested k in every month")
    precision_at_k = top.groupby("month").recall_next_12m.mean().reindex(months, fill_value=0).mean()
    false_counts = scored.loc[flagged & (y == 0)].groupby("month").size().reindex(months, fill_value=0)
    hits = scored.loc[flagged & (y == 1)].copy()
    hits = hits.sort_values("as_of_date").drop_duplicates(KEYS + ["next_recall_date"])
    lead_days = (hits.next_recall_date - hits.as_of_date).dt.days
    if not lead_days.between(1, 365).all():
        raise ValueError("Lead time outside the forecast horizon")
    precision, recall, _ = precision_recall_curve(y, scores)
    return {"pr_auc": float(auc(recall, precision)), "roc_auc": float(roc_auc_score(y, scores)),
            "precision_at_k": float(precision_at_k), "k": k,
            "false_alerts_per_month": float(false_counts.mean()),
            "median_lead_time_months": float((lead_days / 30.4375).median()) if len(hits) else None}
