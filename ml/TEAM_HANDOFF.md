# Monthly recall model: team handoff

## Delivered files

- `data/processed/backend_handoff/predictions.parquet`: 566,672 group-month predictions.
- `data/processed/backend_handoff/model_results.csv`: evaluation results for three classifiers plus a complaint-count baseline.
- `ml/artifacts/backend_handoff/model.joblib`: selected calibrated Logistic Regression.
- `ml/artifacts/runtime_versions.json`: exact runtime versions used for saved models.

The two output files are explicitly tracked in this submission. Raw data, other
model binaries, experiments, logs, charts and local editor settings are excluded.
Do not load both the older baseline predictions and this final export as one run.

## Output contract

A group is make + model + model_year + system. Keys are uppercase, whitespace
normalized, and the system is taken before the first colon, matching the backend
normalization inspected for this delivery. System alias remapping is not applied.

Prediction columns: make, model, model_year, system, month, risk_score,
risk_category, predicted_recall_12m, model_version.

Result columns: model_name, model_version, eval_start, eval_end, pr_auc, roc_auc,
precision_at_k, k, false_alerts_per_month, median_lead_time_months.

Categories: CRITICAL >=0.8, HIGH >=0.6, MODERATE >=0.4, otherwise LOW.
The separate selected LR binary threshold is 0.2022343107486276.
Scores are available at month end; month is stored as its first day.
The label is a matching recall 1-365 days after month end.
Exports cover January 2023 through October 2026. Groups become eligible only after
20 complaints have accumulated by the observation month.

## Reproduce

Run from the repository root, using raw NHTSA FLAT_CMPL.zip and
FLAT_RCL_POST_2010.zip in <raw-folder>:

```powershell
python -m pip install -r ml/requirements.txt
python ml/src/build_training_dataset.py --raw-dir <raw-folder>
python ml/src/run_model_pipeline.py
python ml/src/export_backend_handoff.py
```

The builder refuses to replace existing outputs without --overwrite; use a clean
checkout for a rebuild. These commands regenerate datasets, the baseline models,
training_report.json and final calibrated exports; the large intermediate files
are intentionally not part of this submission. Install matching recorded versions
when loading the supplied joblib model. Only load trusted model artifacts.
The original train_models.py scaffold is not the executed training entry point.

Base training: 2010-2017. Calibration: 2019. Calibration checks and binary threshold
selection: 2021. Test: January 2023-October 2025 (401,611 group-months).
Each preceding period's 365-day outcomes mature before the next period starts.
The selected family was retained from the original validation selection; test data
was not used to pick a new family. Thresholds maximize validation F0.5.

## Results

| Model | Monthly Precision@50 | Threshold precision | Threshold recall | False alerts/month |
| --- | ---: | ---: | ---: | ---: |
| Logistic Regression | 15.82% | 16.91% | 6.12% | 33.24 |
| Random Forest | 11.71% | 12.10% | 5.14% | 41.24 |
| Gradient Boosting | 10.82% | 11.58% | 3.14% | 26.50 |
| Complaint count baseline | 13.18% | 5.15% | 39.26% | 798.65 |

PR-AUC in this delivery uses trapezoidal area under the precision-recall curve;
average precision is a different calculation and should not be compared as if identical.
Precision@50 is averaged over calendar months. False alerts are flagged negative
group-months averaged over calendar months. Lead time counts the earliest qualifying
true alert per group/next-recall-date event. LR median lead is 8.57 months among
detected events only; it does not describe all recalls.

## Complaint-count baseline

`Complaint_Count_Baseline` uses only the number of complaints in the observation
month. It is evaluated on the same eligible vehicle-group months, January
2023-October 2025, as all classifiers. Precision@50 uses the same monthly averaging
and deterministic make/model/model_year/system tie breaking. Tied counts at the
top-50 boundary are resolved by those keys.

The raw-count alert cutoff is >= 2 complaints,
selected on 2021 validation using the same F0.5 objective as the classifiers.
The internal count/(1+count) transform preserves ordering and is not a calibrated
recall probability. It is used only for evaluation, never as an exported risk_score.
The baseline is a comparator and does not replace the selected Logistic Regression.

The baseline and LR have different validation-selected cutoffs and alert workloads;
compare Precision@50 at the common 50-case budget. Threshold-based false-alert counts
describe each policy's own workload. These reused test results are exploratory.

For team agreement: use predicted_recall_12m for binary alerts and sort by risk_score.
A separate top-50 investigation queue can always show ranked cases. Top-50 membership
alone does not mean the threshold was crossed. Keep the calibrated scores and fixed
category values; changing dashboard behavior belongs to the integration team.

## Verification and limitations

The retained local test suite passes 28 ML tests. Tests are not included in this
minimal ten-file delivery. Both final files passed actual backend preparation
functions with zero rejected rows. All three models' exported metrics were
independently reproduced on all test rows, and 1,000 selected-model exported scores
were reproduced. These checks do not verify live database entity coverage.

The test periods were inspected during earlier experiments; these are retrospective
exploratory results, not a fresh independent test. Source coverage is inferred from
the latest recall date; historical records can be revised. The low threshold recall
is a material weakness. Calibration checked on 2021 cannot guarantee future accuracy.

Ghadeer's real text features are pending. This baseline calculates its own numeric
trend and safety features; it has not consumed Aya/Roaa's separate feature outputs.
Coordinate shared key normalization, feature ownership and model evaluation with
Roaa before merging. Proposed changes to the alert policy have not been implemented.

## Backend integration

Review against the team's current main, which contains the database and dashboard
implementation. Backend/frontend changes are outside this submission. Faisal needs
to load matching entities and monthly features before predictions; these are not
included as extra delivery files. The builder can generate monthly_features.parquet.
From backend/, use the team's existing loaders with explicit final file paths:

```powershell
python -m scripts.load_predictions --path ../data/processed/backend_handoff/predictions.parquet
python -m scripts.load_model_results --path ../data/processed/backend_handoff/model_results.csv
```

These commands were not run against the shared database. Full API/query tests are
blocked locally by missing FastAPI and an unsupported SQLAlchemy distinct_on import.
Dashboard behavior and application speed remain unverified.

## Output checksums (SHA-256)

- `predictions.parquet`: `5cef5ada762c3c6dcdee909536fba105a2bb5f66d8aad2b015824aceb6f6075b`
- `model_results.csv`: `647efb4ed9afa873e1d97859614cdae2e8976b2f98a08725fae766f8f0a10193`
