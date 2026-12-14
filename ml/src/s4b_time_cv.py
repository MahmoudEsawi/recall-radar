"""
s4b: rolling time-based evaluation (time-series cross-validation).

One train/test split can be lucky or unlucky. Here every model is evaluated on
several years in turn, always trained only on the years before:
    train 2016-2020 -> test 2021
    train 2016-2021 -> test 2022
    ...
    train 2016-2024 -> test 2025 (up to the label cutoff)
and the results are averaged. Each model is run twice: without and with the
s3b text features, to answer "does the text help?" on more than one year.

Folds start in 2021 because the s3b text models were fitted on complaints up to
2020; testing earlier years with them would leak.

Run after s4 (it reads the table s4 saves).
Input:  data/processed/training_table.parquet
Output: data/processed/time_cv_results.csv
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sklearn.utils.class_weight import compute_sample_weight

TABLE_PATH = "data/processed/training_table.parquet"
OUT = Path("data/processed")
TEST_YEARS = [2021, 2022, 2023, 2024, 2025]
TRAIN_START = pd.Timestamp("2016-01-01")
K = 10

BASE_FEATURES = ["complaints", "expected", "spike_ratio", "neg_log_p", "slope12", "rel_slope12", "spike_flag",
                 "cmpl_3m", "cmpl_12m", "spikes_6m", "crash_share_12m", "fire_share_12m", "injury_share_12m",
                 "vehicle_age", "had_prior_recall", "months_since_recall"]
TEXT_FEATURES = ["text_safety_12m", "danger_share_12m", "top_cluster_share_12m"]

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)


def make_models():   # KNN is left out here: too slow to refit 10 times
    return {
        "Logistic Regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
        "Decision Tree": DecisionTreeClassifier(max_depth=6, min_samples_leaf=50, class_weight="balanced", random_state=0),
        "Random Forest": RandomForestClassifier(n_estimators=150, min_samples_leaf=20, class_weight="balanced_subsample",
                                                n_jobs=-1, random_state=0),
        "Gradient Boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=0),
    }


def X_of(df, feats):
    x = df[feats].astype(float)
    return np.sign(x) * np.log1p(np.abs(x))


def precision_at_k(df, s, k=K):
    d = df[["month", "label"]].assign(s=s)
    top = d.sort_values("s", ascending=False).groupby("month").head(k)
    return float(top.groupby("month")["label"].mean().mean())


def scores(df, s):
    return {"pr_auc": average_precision_score(df["label"], s), "roc_auc": roc_auc_score(df["label"], s),
            "precision_at_k": precision_at_k(df, s), "positive_rate": df["label"].mean()}


data = pd.read_parquet(TABLE_PATH)
data["month"] = pd.to_datetime(data["month"])
has_text = all(f in data.columns for f in TEXT_FEATURES)
feature_sets = {"without text": BASE_FEATURES}
if has_text:
    feature_sets["with text"] = BASE_FEATURES + TEXT_FEATURES
print("Rows:", len(data), "| feature sets:", list(feature_sets))

rows = []
for year in TEST_YEARS:
    train = data[(data["month"] >= TRAIN_START) & (data["month"] < pd.Timestamp(f"{year}-01-01"))]
    test = data[data["month"].dt.year == year]
    if test.empty or test["label"].nunique() < 2:
        continue
    print(f"\nTest {year}: train {len(train)} rows ({train['label'].mean():.1%} positive) | "
          f"test {len(test)} rows ({test['label'].mean():.1%} positive)")
    rows.append({"test_year": year, "model_name": "Count baseline (3-month complaints)", "features": "-",
                 **scores(test, test["cmpl_3m"].values)})
    for fs_name, feats in feature_sets.items():
        ytr = train["label"].values
        for name, m in make_models().items():
            if name == "Gradient Boosting":
                m.fit(X_of(train, feats), ytr, sample_weight=compute_sample_weight("balanced", ytr))
            else:
                m.fit(X_of(train, feats), ytr)
            rows.append({"test_year": year, "model_name": name, "features": fs_name,
                         **scores(test, m.predict_proba(X_of(test, feats))[:, 1])})
        print("  done:", fs_name)

cv = pd.DataFrame(rows)
OUT.mkdir(parents=True, exist_ok=True)
cv.to_csv(OUT / "time_cv_results.csv", index=False)

print("\nPer year (PR-AUC / Precision@10):")
print(cv.pivot_table(index=["model_name", "features"], columns="test_year",
                     values=["pr_auc", "precision_at_k"]).round(3).to_string())

summary = (cv.groupby(["model_name", "features"])
             .agg(pr_auc_mean=("pr_auc", "mean"), pr_auc_std=("pr_auc", "std"),
                  p_at_10_mean=("precision_at_k", "mean"), p_at_10_std=("precision_at_k", "std"),
                  roc_auc_mean=("roc_auc", "mean"), years=("test_year", "count"))
             .sort_values("pr_auc_mean", ascending=False).round(3))
print(f"\nAverage over {cv['test_year'].nunique()} test years (random PR-AUC = average positive rate "
      f"{cv.groupby('test_year')['positive_rate'].first().mean():.3f}):")
print(summary.to_string())
print("\nSaved", OUT / "time_cv_results.csv")
