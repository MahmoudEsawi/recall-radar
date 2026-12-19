"""Train monthly recall classifiers with purged temporal holdouts.

Run from the repository root: python ml/src/run_model_pipeline.py
Exports only months after the test boundary; never backfills training years.
Model selection and the alert threshold use validation data only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (average_precision_score, auc, precision_recall_curve,
                             precision_score, recall_score, roc_auc_score)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits

from build_training_dataset import FEATURES, KEYS

ROOT = Path(__file__).resolve().parents[2]
NUMERIC = FEATURES + ["vehicle_age"]


def inputs(frame):
    out = frame[FEATURES + ["system"]].copy()
    out["vehicle_age"] = frame["month"].dt.year - frame["model_year"]
    return out


def temporal_partitions(frame, validation_start, test_start):
    validation_start, test_start = pd.Timestamp(validation_start), pd.Timestamp(test_start)
    if validation_start >= test_start:
        raise ValueError("Validation must precede test")
    # A month's label must have matured before the next partition begins.
    train = frame.loc[frame["horizon_end"] < validation_start].copy()
    valid = frame.loc[(frame["month"] >= validation_start) &
                      (frame["horizon_end"] < test_start)].copy()
    test = frame.loc[frame["month"] >= test_start].copy()
    for name, part in (("train", train), ("validation", valid), ("test", test)):
        if part.empty or part["recall_next_12m"].nunique() != 2:
            raise ValueError(f"{name} must contain both target classes")
    return train, valid, test


def choose_threshold(y, probability):
    precision, recall, thresholds = precision_recall_curve(y, probability)
    # F0.5 prioritizes precision. Threshold is frozen before opening test labels.
    scores = 1.25 * precision[:-1] * recall[:-1] / np.maximum(
        0.25 * precision[:-1] + recall[:-1], 1e-15)
    return float(thresholds[np.argmax(scores)])


def metrics(frame, probability, threshold, k):
    scored = frame.copy()
    scored["probability"] = probability
    y = scored["recall_next_12m"].to_numpy()
    predicted = probability >= threshold
    precision, recall, _ = precision_recall_curve(y, probability)
    top = scored.sort_values(["month", "probability"], ascending=[True, False],
                             kind="stable").groupby("month", sort=True).head(k)
    # One lead-time observation per matched group/recall, using its earliest alert.
    hits = scored.loc[predicted & (y == 1)].copy()
    hits = hits.sort_values("as_of_date").drop_duplicates(KEYS + ["next_recall_date"])
    lead = (hits["next_recall_date"] - hits["as_of_date"]).dt.days / 30.4375
    months = len(pd.period_range(scored["month"].min(), scored["month"].max(), freq="M"))
    return {"pr_auc": float(auc(recall, precision)),
            "average_precision": float(average_precision_score(y, probability)),
            "roc_auc": float(roc_auc_score(y, probability)),
            "precision_at_k": float(top.groupby("month")["recall_next_12m"].mean().mean()),
            "false_alerts_per_month": float((predicted & (y == 0)).sum() / months),
            "median_lead_time_months": float(lead.median()) if len(lead) else None,
            "precision": float(precision_score(y, predicted, zero_division=0)),
            "recall": float(recall_score(y, predicted, zero_division=0)),
            "alert_count": int(predicted.sum()), "matched_recall_events": len(hits)}


def candidates():
    def preprocessing(scale=False):
        numeric = make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                                StandardScaler()) if scale else SimpleImputer(
                                    strategy="median", add_indicator=True)
        return ColumnTransformer([
            ("numeric", numeric, NUMERIC),
            ("system", OneHotEncoder(handle_unknown="ignore"), ["system"])])
    return {
        "Logistic_Regression": make_pipeline(preprocessing(True), LogisticRegression(
            max_iter=1000, class_weight="balanced", random_state=42)),
        "Random_Forest": make_pipeline(preprocessing(), RandomForestClassifier(
            n_estimators=100, max_depth=14, min_samples_leaf=30,
            class_weight="balanced_subsample", n_jobs=2, random_state=42)),
        # Histogram boosting uses numeric features, avoiding arbitrary category codes.
        "Gradient_Boosting": make_pipeline(ColumnTransformer([
            ("numeric", "passthrough", NUMERIC)]), HistGradientBoostingClassifier(
                max_iter=120, max_leaf_nodes=15, learning_rate=0.08,
                l2_regularization=5, early_stopping=False, random_state=42)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data" / "processed")
    parser.add_argument("--validation-start", default="2019-01-01")
    parser.add_argument("--test-start", default="2022-01-01")
    parser.add_argument("--k", type=int, default=20)
    args = parser.parse_args()
    if args.k < 1:
        parser.error("k must be positive")
    data_path = args.data_dir / "training_dataset.parquet"
    frame = pd.read_parquet(data_path)
    train, valid, test = temporal_partitions(frame, args.validation_start, args.test_start)
    partitions = {}
    for name, part in (("train", train), ("validation", valid), ("test", test)):
        partitions[name] = {"rows": len(part), "positives": int(part.recall_next_12m.sum()),
                            "start": str(part.month.min().date()), "end": str(part.month.max().date())}
    print(json.dumps(partitions, indent=2), flush=True)
    X_train, X_valid, X_test = [inputs(p) for p in (train, valid, test)]
    models, thresholds, validation_scores = candidates(), {}, {}
    artifact_dir = ROOT / "ml" / "artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    for name, model in models.items():
        print(f"Training {name}...", flush=True)
        with threadpool_limits(limits=2):
            model.fit(X_train, train.recall_next_12m)
            probability = model.predict_proba(X_valid)[:, 1]
        validation_scores[name] = float(average_precision_score(valid.recall_next_12m, probability))
        thresholds[name] = choose_threshold(valid.recall_next_12m, probability)
        joblib.dump(model, artifact_dir / f"{name}.joblib")
        print(f"Validation AP={validation_scores[name]:.5f}; threshold={thresholds[name]:.5f}", flush=True)
    champion = max(validation_scores, key=validation_scores.get)
    version = "monthly-v1-" + hashlib.sha256(data_path.read_bytes()).hexdigest()[:10]
    results, detail = [], {}
    for name, model in models.items():
        with threadpool_limits(limits=2):
            probability = model.predict_proba(X_test)[:, 1]
        measure = metrics(test, probability, thresholds[name], args.k)
        detail[name] = measure
        results.append({"model_name": name, "model_version": version,
                        "eval_start": str(test.month.min().date()),
                        "eval_end": str(test.as_of_date.max().date()), "k": args.k,
                        **{key: measure[key] for key in ("pr_auc", "roc_auc", "precision_at_k",
                            "false_alerts_per_month", "median_lead_time_months")},
                        "notes": json.dumps({"selected": name == champion,
                            "validation_average_precision": validation_scores[name],
                            "alert_threshold": thresholds[name],
                            "precision_at_k_definition": "mean monthly precision among top k groups",
                            "lead_time_definition": "earliest true alert per group/next-recall date",
                            "limitations": "Numeric/safety baseline; no NLP features; source coverage proxy; retrospective snapshots; uncalibrated scores"})})
        print(f"Test {name}: {json.dumps(measure)}", flush=True)
    pd.DataFrame(results).to_csv(args.data_dir / "model_results.csv", index=False)
    model, threshold = models[champion], thresholds[champion]
    joblib.dump(model, artifact_dir / "model.joblib")
    features = pd.read_parquet(args.data_dir / "monthly_features.parquet")
    features = features.loc[features.month >= pd.Timestamp(args.test_start)].reset_index(drop=True)
    probabilities = []
    for start in range(0, len(features), 50000):
        with threadpool_limits(limits=2):
            probabilities.append(model.predict_proba(inputs(features.iloc[start:start+50000]))[:, 1])
    probability = np.concatenate(probabilities)
    output = features[KEYS + ["month"]].copy()
    output["risk_score"] = probability
    output["predicted_recall_12m"] = (probability >= threshold).astype("int8")
    # Operational score bands, not calibrated event probabilities.
    output["risk_category"] = np.select(
        [probability >= max(threshold, .75), probability >= threshold, probability >= threshold / 2],
        ["CRITICAL", "HIGH", "MODERATE"], default="LOW")
    output["model_version"] = version
    if output.duplicated(KEYS + ["month", "model_version"]).any():
        raise ValueError("Duplicate prediction keys")
    if not output.risk_score.between(0, 1).all():
        raise ValueError("Invalid probabilities")
    output.to_parquet(args.data_dir / "predictions.parquet", index=False)
    report = {"model_version": version, "selected_model": champion,
              "selection_metric": "validation average precision", "partitions": partitions,
              "purge_rule": "Each training/validation label horizon ends before next split begins",
              "validation_scores": validation_scores, "thresholds": thresholds,
              "test_metrics": detail, "test_prevalence": float(test.recall_next_12m.mean()),
              "prediction_rows": len(output), "prediction_start": str(output.month.min().date()),
              "prediction_end": str(output.month.max().date()),
              "features": NUMERIC + ["system (LR/RF only)"],
              "dataset_sha256": hashlib.sha256(data_path.read_bytes()).hexdigest(),
              "limitations": ["Coverage end inferred from latest recall; not independently certified.",
                              "No text/clustering features available in this run.",
                              "Current snapshots may include historical record revisions.",
                              "Risk scores are uncalibrated model scores, not proven recall probabilities.",
                              "Frozen pre-2019 model exports only months from 2022 onward; no in-sample history.",
                              "No shared database was modified."]}
    (artifact_dir / "training_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Selected {champion}; exported {len(output):,} predictions ({version})", flush=True)


if __name__ == "__main__":
    main()
