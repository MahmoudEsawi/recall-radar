"""Export the backend's exact two-file contract from preserved frozen baseline models.

No base classifier is retrained. Calibration: 2019; threshold/calibration checks:
2021; exports/test: 2023 onward. Full label-horizon gaps are enforced.
Run from repository root: python ml/src/export_backend_handoff.py
"""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import brier_score_loss, log_loss, average_precision_score, precision_score, recall_score
from threadpoolctl import threadpool_limits

from build_training_dataset import ROOT, KEYS
from run_model_pipeline import inputs, choose_threshold
from handoff_contract import (PREDICTION_COLUMNS, RESULT_COLUMNS, categories, timeline,
                              contract_metrics, complaint_count_scores)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def complaint_count_result(validation, test, dataset_hash, k=50):
    """Evaluate current-month complaint counts on the same purged holdouts.

    F0.5 chooses a count cutoff on validation only. Counts are transformed
    monotonically for metric reuse; they are not calibrated probabilities.
    The selected trained model and prediction export are not changed.
    """
    if validation.empty or test.empty or validation.horizon_end.max() >= test.month.min():
        raise ValueError("Baseline validation labels must mature before test starts")
    valid_scores = complaint_count_scores(validation.complaints)
    test_scores = complaint_count_scores(test.complaints)
    threshold = choose_threshold(validation.recall_next_12m, valid_scores)
    count_threshold = int(validation.loc[valid_scores >= threshold, "complaints"].min())
    measures = contract_metrics(test, test_scores, threshold, k=k)
    row = {"model_name": "Complaint_Count_Baseline",
           "model_version": f"count_monthly_v1_{dataset_hash[:8]}",
           "eval_start": str(test.month.min().date()),
           "eval_end": str(test.as_of_date.max().date()), **measures}
    flagged = test_scores >= threshold
    detail = {"feature": "complaints in the observation month",
              "score_transform": "count/(1+count); ranking score, not a probability",
              "threshold_selection": "2021 validation F0.5; test outcomes never used",
              "minimum_complaints_for_alert": count_threshold,
              "normalized_threshold": threshold,
              "model_version": row["model_version"],
              "test_metrics": measures,
              "test_alert_precision": float(precision_score(test.recall_next_12m, flagged, zero_division=0)),
              "test_alert_recall": float(recall_score(test.recall_next_12m, flagged, zero_division=0)),
              "tie_break": "make, model, model_year, system ascending within month",
              "selected_for_predictions": False}
    return row, detail


def main():
    data, artifacts = ROOT / "data" / "processed", ROOT / "ml" / "artifacts"
    out = data / "backend_handoff"
    metadata = artifacts / "backend_handoff"
    out.mkdir(parents=True, exist_ok=True)
    metadata.mkdir(parents=True, exist_ok=True)
    original_paths = [data / "predictions.parquet", data / "model_results.csv", artifacts / "model.joblib"]
    before = {str(p.relative_to(ROOT)): digest(p) for p in original_paths}
    # Keep a byte-identical backup as well as retaining the default files in place.
    backup = metadata / "original_backup"
    backup.mkdir(exist_ok=True)
    for path in original_paths:
        destination = backup / path.name
        if destination.exists() and digest(destination) != digest(path):
            raise ValueError("Existing baseline backup differs; refusing to replace it")
        if not destination.exists():
            shutil.copy2(path, destination)
    source = json.loads((artifacts / "training_report.json").read_text())
    if digest(data / "training_dataset.parquet") != source["dataset_sha256"]:
        raise ValueError("Dataset no longer matches the saved models")
    frame = pd.read_parquet(data / "training_dataset.parquet")
    train, calibration, validation, test = [p.reset_index(drop=True) for p in timeline(frame)]
    periods = {}
    for name, part in (("base_training", train), ("calibration", calibration), ("validation", validation), ("test", test)):
        periods[name] = {"rows": len(part), "month_start": str(part.month.min().date()),
                         "month_end": str(part.month.max().date()),
                         "last_label_horizon": str(part.horizon_end.max().date())}
    X_cal, X_valid, X_test = [inputs(p) for p in (calibration, validation, test)]
    models, model_details, results = {}, {}, []
    # Keep the previously selected family; do not select a new winner on reused test data.
    selected = source["selected_model"]
    names = {"Logistic_Regression": "lr", "Random_Forest": "rf", "Gradient_Boosting": "gb"}
    for name, prefix in names.items():
        print(f"Calibrating frozen {name} on 2019...", flush=True)
        base = joblib.load(artifacts / f"{name}.joblib")
        calibrated = CalibratedClassifierCV(FrozenEstimator(base), method="sigmoid", ensemble=False)
        with threadpool_limits(limits=2):
            calibrated.fit(X_cal, calibration.recall_next_12m)
            raw_valid = base.predict_proba(X_valid)[:, 1]
            calibrated_valid = calibrated.predict_proba(X_valid)[:, 1]
        y = validation.recall_next_12m
        checks = {"raw_brier": float(brier_score_loss(y, raw_valid)),
                  "calibrated_brier": float(brier_score_loss(y, calibrated_valid)),
                  "raw_log_loss": float(log_loss(y, raw_valid)),
                  "calibrated_log_loss": float(log_loss(y, calibrated_valid))}
        accepted = checks["calibrated_brier"] < checks["raw_brier"] and checks["calibrated_log_loss"] < checks["raw_log_loss"]
        model, valid_probability = (calibrated, calibrated_valid) if accepted else (base, raw_valid)
        threshold = choose_threshold(y, valid_probability)
        version = f"{prefix}_{'sigmoid' if accepted else 'raw'}_v2_{source['dataset_sha256'][:8]}"
        with threadpool_limits(limits=2):
            test_probability = model.predict_proba(X_test)[:, 1]
        measures = contract_metrics(test, test_probability, threshold, k=50)
        results.append({"model_name": name, "model_version": version,
                        "eval_start": str(test.month.min().date()),
                        "eval_end": str(test.as_of_date.max().date()), **measures})
        detail = {"calibration_accepted": accepted, "calibration_validation": checks,
                  "threshold": threshold, "model_version": version,
                  "validation_average_precision": float(average_precision_score(y, valid_probability)),
                  "test_metrics": measures,
                  "test_brier": float(brier_score_loss(test.recall_next_12m, test_probability)),
                  "test_average_precision": float(average_precision_score(test.recall_next_12m, test_probability)),
                  "test_alert_precision": float(precision_score(test.recall_next_12m, test_probability >= threshold, zero_division=0)),
                  "test_alert_recall": float(recall_score(test.recall_next_12m, test_probability >= threshold, zero_division=0))}
        model_details[name] = detail
        models[name] = model
        joblib.dump(model, metadata / f"{name}.joblib")
        print(f"{name}: calibration accepted={accepted}; threshold={threshold:.6f}; {json.dumps(checks)}", flush=True)
    count_row, count_baseline = complaint_count_result(validation, test, source["dataset_sha256"])
    results.append(count_row)
    results = pd.DataFrame(results)[RESULT_COLUMNS]
    assert not results.model_name.duplicated().any()
    results.to_csv(out / "model_results.csv", index=False)
    model = models[selected]
    joblib.dump(model, metadata / "model.joblib")
    feature_frame = pd.read_parquet(data / "monthly_features.parquet")
    feature_frame = feature_frame.loc[feature_frame.month >= test.month.min()].reset_index(drop=True)
    # Feature keys are retained exactly; no alias remapping is performed at export time.
    assert feature_frame.month.dt.day.eq(1).all()
    probabilities = []
    for start in range(0, len(feature_frame), 50000):
        with threadpool_limits(limits=2):
            probabilities.append(model.predict_proba(inputs(feature_frame.iloc[start:start+50000]))[:, 1])
    probability = np.concatenate(probabilities)
    threshold = model_details[selected]["threshold"]
    predictions = feature_frame[KEYS + ["month"]].copy()
    predictions["risk_score"] = probability
    predictions["risk_category"] = categories(probability)
    predictions["predicted_recall_12m"] = (probability >= threshold).astype("int8")
    predictions["model_version"] = model_details[selected]["model_version"]
    predictions = predictions[PREDICTION_COLUMNS]
    assert not predictions.duplicated(KEYS + ["month"]).any()
    assert predictions.risk_score.between(0, 1).all()
    predictions.to_parquet(out / "predictions.parquet", index=False)
    assert list(pd.read_parquet(out / "predictions.parquet").columns) == PREDICTION_COLUMNS
    assert list(pd.read_csv(out / "model_results.csv").columns) == RESULT_COLUMNS
    archive = out / "backend_handoff.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for filename in ("predictions.parquet", "model_results.csv"):
            bundle.write(out / filename, arcname=filename)
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.namelist() == ["predictions.parquet", "model_results.csv"]
        assert bundle.testzip() is None
        for filename in bundle.namelist():
            assert hashlib.sha256(bundle.read(filename)).hexdigest() == digest(out / filename)
    report = {"selected_model": selected, "prediction_rows": len(predictions), "result_rows": len(results),
              "prediction_columns": PREDICTION_COLUMNS, "result_columns": RESULT_COLUMNS,
              "optional_top_risk_factors": "omitted; backend supports absent column",
              "periods": periods, "model_details": model_details,
              "complaint_count_baseline": count_baseline,
              "category_boundaries": {"CRITICAL": .8, "HIGH": .6, "MODERATE": .4},
              "category_counts": {str(k): int(v) for k, v in predictions.risk_category.value_counts().items()},
              "prediction_start": str(predictions.month.min().date()), "prediction_end": str(predictions.month.max().date()),
              "precision_at_k": "Average over test calendar months of positives among 50 highest-probability groups; deterministic key tie-breaks",
              "false_alert": "Flagged group-month with no matching recall in days 1-365 after month end; averaged over test calendar months",
              "lead_time": "Earliest qualifying true alert in evaluation period per group/next-recall-date; days from month end to recall divided by 30.4375; median over detected events",
              "availability": "Predictions are available at month end; all fit/calibration/threshold labels mature before January 2023",
              "test_status": "Previously inspected test months reused; retrospective exploratory evaluation, not a fresh independent test",
              "limitations": ["No NLP features", "Coverage end remains an inferred snapshot proxy", "Historical record revisions can affect retrospective features",
                              "Calibration is checked on 2021 and cannot guarantee accurate probabilities under later distribution changes",
                              "No predictions before January 2023 are included because calibration/threshold decisions were not available then"],
              "default_files_replaced": False, "baseline_sha256": before,
              "file_sha256": {filename: digest(out / filename) for filename in ("predictions.parquet", "model_results.csv")}}
    for path in original_paths:
        assert digest(path) == before[str(path.relative_to(ROOT))]
    (metadata / "handoff_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = ["# RecallRadar: backend baseline export", "", "Generated 13 December 2026.", "",
             f"Selected family: **{selected}**. Predictions: **{len(predictions):,}**. Model-result rows: **{len(results)}**.", "",
             "Files: `data/processed/backend_handoff/predictions.parquet`, `model_results.csv`, and a ZIP containing only those two files.", "",
             "## Exact contract", "", "- Category cutoffs: CRITICAL >=0.8; HIGH >=0.6; MODERATE >=0.4; otherwise LOW.",
             "- Binary thresholds are chosen on 2021 validation using F0.5; categories and 0/1 decisions are separate.",
             "- Precision@50 is averaged across test months. False alerts are counted per group-month and averaged across months.",
             "- Lead time uses the earliest true alert for each matched group/recall-date event, measured from month end.",
             "- The optional top_risk_factors column is omitted. No extra notes column is added to model_results.csv.", "",
             "## Probability calibration and dates", "",
             "Base classifiers remain frozen. Sigmoid calibration fits on 2019, and its Brier score/log loss are checked on 2021 validation.",
             "Calibration is adopted per model only when both validation measures improve. Models that fail retain raw probabilities, explicitly marked in their versions/report.",
             "Full 365-day label-horizon gaps separate base training, calibration, validation and exported predictions.",
             "**Export starts January 2023**, after all calibration/threshold labels mature. Original 2022 predictions remain in the preserved baseline files.", "",
             "## Models and thresholds", "", "| Model | Calibration adopted | Binary threshold | Precision@50 | False alerts/month |",
             "| --- | --- | ---: | ---: | ---: |"]
    for name, detail in model_details.items():
        measure = detail["test_metrics"]
        lines.append(f"| {name} | {detail['calibration_accepted']} | {detail['threshold']:.6f} | {measure['precision_at_k']:.1%} | {measure['false_alerts_per_month']:.1f} |")
    count_metrics = count_baseline["test_metrics"]
    lines += ["", "## Complaint-count comparator", "",
              "Complaint_Count_Baseline ranks groups by complaints in the observation month, with key-based tie breaking.",
              "It uses the same test rows, dates, k=50 and metric definitions as the classifiers.",
              f"Its count cutoff is >= {count_baseline['minimum_complaints_for_alert']}, selected on 2021 validation by F0.5.",
              "The internal count/(1+count) transform preserves ordering and is not a recall probability.",
              f"Precision@50: {count_metrics['precision_at_k']:.2%}; false alerts/month: {count_metrics['false_alerts_per_month']:.2f}.",
              "This comparator adds a fourth result row; selected-model predictions remain unchanged."]
    lines += ["", "## Limitations", "", *["- " + value for value in report["limitations"]],
              "- The test months were already inspected earlier. The reported comparison is exploratory, not fresh independent confirmation.",
              "- No database or GitHub write was performed. The original model, report and default exports are unchanged.", "",
              "Load these explicit paths with the existing backend loaders; entities/features must be loaded first.", "",
              "```powershell", "cd backend", "python -m scripts.load_predictions --path ../data/processed/backend_handoff/predictions.parquet",
              "python -m scripts.load_model_results --path ../data/processed/backend_handoff/model_results.csv", "```", "",
              "The commands above are instructions only; they were not executed against a shared database."]
    (metadata / "BACKEND_HANDOFF.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"selected_model": selected, "prediction_rows": len(predictions), "result_rows": len(results),
                      "category_counts": report["category_counts"], "prediction_start": report["prediction_start"],
                      "prediction_end": report["prediction_end"], "exports": "data/processed/backend_handoff"}, indent=2), flush=True)


if __name__ == "__main__":
    main()
