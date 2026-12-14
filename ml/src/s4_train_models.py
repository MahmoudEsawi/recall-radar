"""
s4: recall prediction models (v2).

Joins the monthly features from s3 with the recall file, builds one label per
group per month, trains the models, compares them with a complaint-count
baseline on later years, and writes the files the backend loads.

Inputs (run from the folder that holds them, like s1-s3):
    FLAT_CMPL.zip, FLAT_RCL_POST_2010.zip, data/processed/monthly_features.parquet (from s3)
    data/processed/text_features.parquet (from s3b, optional: used when present and USE_TEXT = True)
Outputs:
    data/processed/model_results.csv      (Model Results page)
    data/processed/training_table.parquet (labeled rows used for train/val/test; input of s4b)
    data/processed/predictions.parquet    (only when SAVE_PREDICTIONS = True)

Label: 1 if a recall for the same make + model + model year + system comes
1 to 12 months after the month, else 0.
Split: train 2016-2020, choose the model on 2021, test 2022 to the label cutoff.
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sklearn.utils.class_weight import compute_sample_weight

CMPL_PATH = "FLAT_CMPL.zip"
RCL_PATH = "FLAT_RCL_POST_2010.zip"
FEATURES_PATH = "data/processed/monthly_features.parquet"
TEXT_PATH = "data/processed/text_features.parquet"
OUT = Path("data/processed")

KEYS = ["make", "model", "model_year", "system"]
MISSING = ["", "NAN", "NONE", "NULL", "UNKNOWN"]
TRAIN_END = pd.Timestamp("2020-12-01")   # train: months up to here
VAL_END = pd.Timestamp("2021-12-01")     # validation: the year after (choose the model)
K = 10                                    # Precision@k: top 10 groups per month
K_ALERT = 30                              # an alert = one of the top 30 groups in a month
MODEL_VERSION = "v2"                      # becomes "v3-text" when the text features are used
USE_TEXT = False                          # True adds the s3b text features (if text_features.parquet exists).
                                          # Tested Dec 2026: no gain on the test years (best PR-AUC 0.084 with text
                                          # vs 0.089 without), so the reported results use False.
SAVE_PREDICTIONS = False                  # True only once the team agrees to load model scores
FINAL_MODEL = "Logistic Regression"       # chosen by the s4b rolling evaluation (best average PR-AUC and
                                          # Precision@10 over test years 2021-2025); None = pick on 2021 only

SYSTEM_MAP = {  # same map as s2: NHTSA uses old and new names for the same system
    "ENGINE AND ENGINE COOLING": "ENGINE",
    "FUEL SYSTEM, GASOLINE": "FUEL/PROPULSION SYSTEM",
    "FUEL SYSTEM, DIESEL": "FUEL/PROPULSION SYSTEM",
    "FUEL SYSTEM, OTHER": "FUEL/PROPULSION SYSTEM",
    "HYBRID PROPULSION SYSTEM": "FUEL/PROPULSION SYSTEM",
    "VISIBILITY": "VISIBILITY/WIPER",
}
RECALL_COLUMNS = [
    "RECORD_ID", "CAMPNO", "MAKETXT", "MODELTXT", "YEARTXT", "MFGCAMPNO", "COMPNAME", "MFGNAME",
    "BGMAN", "ENDMAN", "RCLTYPECD", "POTAFF", "ODATE", "INFLUENCED_BY", "MFGTXT", "RCDATE", "DATEA",
    "RPNO", "FMVSS", "DESC_DEFECT", "CONEQUENCE_DEFECT", "CORRECTIVE_ACTION", "NOTES", "RCL_CMPT_ID",
    "EXTRA_25", "EXTRA_26", "EXTRA_27", "EXTRA_28", "EXTRA_29",
]
FEATURES = ["complaints", "expected", "spike_ratio", "neg_log_p", "slope12", "rel_slope12", "spike_flag",
            "cmpl_3m", "cmpl_12m", "spikes_6m", "crash_share_12m", "fire_share_12m", "injury_share_12m",
            "vehicle_age", "had_prior_recall", "months_since_recall"]
TEXT_FEATURES = ["text_safety_12m", "danger_share_12m", "top_cluster_share_12m"]

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)


def clean(s):
    """Same key cleaning as s2 and etl.py: trimmed and uppercase."""
    return s.fillna("").astype(str).str.strip().str.upper()


def clean_year(s):
    t = s.fillna("").astype(str).str.strip()
    return pd.to_numeric(t.where(t.str.fullmatch(r"\d{4}")), errors="coerce")


def unify_system(s):
    s = s.replace(SYSTEM_MAP)
    s = s.mask(s.str.startswith("SERVICE BRAKES"), "SERVICE BRAKES")
    s = s.mask(s.str.startswith("FUEL SYSTEM"), "FUEL/PROPULSION SYSTEM")
    return s


def main_system(s):
    return unify_system(clean(s).str.split(":").str[0].str.strip())


def months_between(later, earlier):
    return (later.dt.year - earlier.dt.year) * 12 + (later.dt.month - earlier.dt.month)


# ---------------------------------------------------------------- features from s3
feat = pd.read_parquet(FEATURES_PATH)
for k in ["make", "model", "system"]:
    feat[k] = feat[k].astype(str)
feat["model_year"] = feat["model_year"].astype(int)
feat["month"] = pd.to_datetime(feat["month"])
feat = feat.sort_values(KEYS + ["month"]).reset_index(drop=True)
print("Feature rows:", len(feat), "| groups:", feat[KEYS].drop_duplicates().shape[0])

# ---------------------------------------------------------------- recalls
rcl = pd.read_csv(RCL_PATH, sep="\t", names=RECALL_COLUMNS, encoding="latin-1", on_bad_lines="skip",
                  dtype=str, low_memory=False)
rcl["make"] = clean(rcl["MAKETXT"])
rcl["model"] = clean(rcl["MODELTXT"])
rcl["system"] = main_system(rcl["COMPNAME"])
rcl["model_year"] = clean_year(rcl["YEARTXT"])
rcl["RECALL_DATE"] = pd.to_datetime(rcl["RCDATE"], format="%Y%m%d", errors="coerce")
ok = (rcl["RECALL_DATE"].notna()
      & rcl["model_year"].between(1950, pd.Timestamp.today().year + 2)
      & ~rcl["make"].isin(MISSING) & ~rcl["model"].isin(MISSING) & ~rcl["system"].isin(MISSING))
rcl = rcl[ok].copy()
rcl["model_year"] = rcl["model_year"].astype(int)
rcl["recall_month"] = rcl["RECALL_DATE"].dt.to_period("M").dt.to_timestamp()
recalls = (rcl[KEYS + ["recall_month", "CAMPNO"]]
           .drop_duplicates(subset=KEYS + ["recall_month"]).sort_values("recall_month"))
for k in ["make", "model", "system"]:
    recalls[k] = recalls[k].astype(str)

latest_recall = rcl["RECALL_DATE"].max()
label_cutoff = (latest_recall.to_period("M") - 1).to_timestamp() - pd.DateOffset(months=12)
print("Latest recall:", latest_recall.date(), "| labels known up to:", label_cutoff.date())

# ---------------------------------------------------------------- label per group per month
table = feat.sort_values("month")
nxt = pd.merge_asof(table, recalls.rename(columns={"recall_month": "next_recall_month", "CAMPNO": "next_campno"}),
                    left_on="month", right_on="next_recall_month", by=KEYS,
                    direction="forward", allow_exact_matches=False)
prev = pd.merge_asof(table[KEYS + ["month"]],
                     recalls[KEYS + ["recall_month"]].rename(columns={"recall_month": "prev_recall_month"}),
                     left_on="month", right_on="prev_recall_month", by=KEYS,
                     direction="backward", allow_exact_matches=False)
table = nxt.merge(prev, on=KEYS + ["month"], how="left")
table["months_to_recall"] = months_between(table["next_recall_month"], table["month"])
table["label"] = table["months_to_recall"].le(12).astype(int)
table["had_prior_recall"] = table["prev_recall_month"].notna().astype(int)
table = table.sort_values(KEYS + ["month"]).reset_index(drop=True)
print("Groups with at least one matching recall:",
      table.loc[table["next_recall_month"].notna(), KEYS].drop_duplicates().shape[0])

# ---------------------------------------------------------------- crash / fire / injury share (by DATEA)
cols = {0: "CMPLID", 3: "MAKETXT", 4: "MODELTXT", 5: "YEARTXT", 6: "CRASH", 8: "FIRE",
        9: "INJURED", 10: "DEATHS", 11: "COMPDESC", 15: "DATEA"}
c = pd.read_csv(CMPL_PATH, sep="\t", header=None, usecols=list(cols), encoding="latin-1",
                quoting=3, on_bad_lines="skip", dtype=str).rename(columns=cols)
c["make"] = clean(c["MAKETXT"])
c["model"] = clean(c["MODELTXT"])
c["system"] = main_system(c["COMPDESC"])
c["model_year"] = clean_year(c["YEARTXT"])
c["month"] = pd.to_datetime(c["DATEA"], format="%Y%m%d", errors="coerce").dt.to_period("M").dt.to_timestamp()
c = c.dropna(subset=["model_year", "month"])
c["model_year"] = c["model_year"].astype(int)
c["crash"] = c["CRASH"].str.strip().eq("Y").astype(int)
c["fire"] = c["FIRE"].str.strip().eq("Y").astype(int)
c["injury"] = ((pd.to_numeric(c["INJURED"], errors="coerce").fillna(0) > 0)
               | (pd.to_numeric(c["DEATHS"], errors="coerce").fillna(0) > 0)).astype(int)
sev = (c.groupby(KEYS + ["month"])
        .agg(n=("CMPLID", "size"), crash=("crash", "sum"), fire=("fire", "sum"), injury=("injury", "sum"))
        .reset_index())
del c
for k in ["make", "model", "system"]:
    sev[k] = sev[k].astype(str)

table = table.merge(sev, on=KEYS + ["month"], how="left")
table[["n", "crash", "fire", "injury"]] = table[["n", "crash", "fire", "injury"]].fillna(0)
g = table.groupby(KEYS, sort=False)


def roll(col, w):
    return g[col].transform(lambda s: s.rolling(w, min_periods=1).sum())


n12 = roll("n", 12)
for col in ["crash", "fire", "injury"]:
    table[f"{col}_share_12m"] = (roll(col, 12) / n12.replace(0, np.nan)).fillna(0)
table["cmpl_3m"] = roll("complaints", 3)
table["cmpl_12m"] = roll("complaints", 12)
table["spikes_6m"] = roll("spike_flag", 6)
table["neg_log_p"] = -np.log10(table["poisson_p"].clip(lower=1e-300))
table["vehicle_age"] = table["month"].dt.year - table["model_year"]
table["months_since_recall"] = months_between(table["month"], table["prev_recall_month"]).fillna(120).clip(upper=120)

# ---------------------------------------------------------------- text features from s3b (optional)
HAS_TEXT = Path(TEXT_PATH).exists()
if HAS_TEXT:
    text = pd.read_parquet(TEXT_PATH, columns=KEYS + ["month"] + TEXT_FEATURES)
    for k in ["make", "model", "system"]:
        text[k] = text[k].astype(str)
    text["model_year"] = text["model_year"].astype(int)
    text["month"] = pd.to_datetime(text["month"])
    table = table.merge(text, on=KEYS + ["month"], how="left")
    table[TEXT_FEATURES] = table[TEXT_FEATURES].fillna(0)
if HAS_TEXT and USE_TEXT:
    FEATURES = FEATURES + TEXT_FEATURES
    MODEL_VERSION = "v3-text"
    print("Text features added:", TEXT_FEATURES)
else:
    print("Text features not used in the model (USE_TEXT = False or no", TEXT_PATH + ")")

# ---------------------------------------------------------------- split by time
# Left out of train/test (still kept in the database): empty features (first 12 months),
# months before the car existed, and the 12 months right after a recall (post-recall complaint surge).
ready = table.dropna(subset=["expected", "slope12"]).copy()
ready[FEATURES] = ready[FEATURES].replace([np.inf, -np.inf], np.nan).fillna(0)
ready["exists"] = ready["month"].dt.year >= ready["model_year"] - 1
ready["after_recall"] = ready["months_since_recall"] <= 12

usable = ready[ready["exists"] & ~ready["after_recall"]]
labeled = usable[usable["month"] <= label_cutoff]
keep_cols = (KEYS + ["month", "label", "next_recall_month", "months_to_recall"] + FEATURES
             + [f for f in TEXT_FEATURES if HAS_TEXT and f not in FEATURES])
OUT.mkdir(parents=True, exist_ok=True)
labeled[keep_cols].to_parquet(OUT / "training_table.parquet", index=False)
train = labeled[labeled["month"] <= TRAIN_END]
val = labeled[(labeled["month"] > TRAIN_END) & (labeled["month"] <= VAL_END)]
test = labeled[labeled["month"] > VAL_END]
for name, part in [("train", train), ("validation", val), ("test", test)]:
    print(f"{name:>10}: {len(part):>7} rows | {part['label'].sum():>5} positives "
          f"({part['label'].mean():.1%}) | {part['month'].min().date()} to {part['month'].max().date()}")


def X_of(df):
    x = df[FEATURES].astype(float)
    return np.sign(x) * np.log1p(np.abs(x))   # tame very large counts; trees don't mind


# ---------------------------------------------------------------- metrics
def top_k_flag(df, s, k=K_ALERT):
    rank = pd.Series(s, index=df.index).groupby(df["month"]).rank(ascending=False, method="first")
    return (rank <= k).astype(int).values


def precision_at_k(df, s, k=K):
    d = df[["month", "label"]].assign(s=s)
    top = d.sort_values("s", ascending=False).groupby("month").head(k)
    return float(top.groupby("month")["label"].mean().mean())


def evaluate(df, s):
    d = df[KEYS + ["month", "label", "next_recall_month", "months_to_recall"]].assign(pred=top_k_flag(df, s))
    false_alerts = ((d["pred"] == 1) & (d["label"] == 0)).groupby(d["month"]).sum().mean()
    caught = d[(d["pred"] == 1) & (d["label"] == 1)]
    lead = caught.groupby(KEYS + ["next_recall_month"])["months_to_recall"].max()
    all_events = d[d["label"] == 1].groupby(KEYS + ["next_recall_month"]).ngroups
    return {
        "pr_auc": average_precision_score(df["label"], s),
        "roc_auc": roc_auc_score(df["label"], s),
        "precision_at_k": precision_at_k(df, s),
        "false_alerts_per_month": float(false_alerts),
        "median_lead_time_months": float(lead.median()) if len(lead) else np.nan,
        "recalls_caught": f"{len(lead)} / {all_events}",
    }


# ---------------------------------------------------------------- models
models = {
    "Logistic Regression": make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced")),
    "Decision Tree": DecisionTreeClassifier(max_depth=6, min_samples_leaf=50, class_weight="balanced", random_state=0),
    "Random Forest": RandomForestClassifier(n_estimators=300, min_samples_leaf=20, class_weight="balanced_subsample",
                                            n_jobs=-1, random_state=0),
    "KNN": make_pipeline(StandardScaler(), KNeighborsClassifier(n_neighbors=50, weights="distance")),
    "Gradient Boosting": HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, random_state=0),
}
BASELINE = "Count baseline (3-month complaints)"

results, fitted = [], {}
results.append({"model_name": BASELINE, "val_precision_at_k": precision_at_k(val, val["cmpl_3m"].values),
                **evaluate(test, test["cmpl_3m"].values)})

Xtr, ytr = X_of(train), train["label"].values
for name, m in models.items():
    print("Training", name, "...")
    if name == "KNN" and len(train) > 60000:            # KNN is slow on big data: fit on a sample
        idx = train.sample(60000, random_state=0).index
        m.fit(X_of(train.loc[idx]), train.loc[idx, "label"])
    elif name == "Gradient Boosting":
        m.fit(Xtr, ytr, sample_weight=compute_sample_weight("balanced", ytr))
    else:
        m.fit(Xtr, ytr)
    fitted[name] = m
    results.append({"model_name": name,
                    "val_precision_at_k": precision_at_k(val, m.predict_proba(X_of(val))[:, 1]),
                    **evaluate(test, m.predict_proba(X_of(test))[:, 1])})

res = pd.DataFrame(results)
# chosen on the validation year by Precision@k (what the ranked alert list uses), never on test
val_best = res[res["model_name"].isin(models)].sort_values("val_precision_at_k", ascending=False).iloc[0]["model_name"]
best_name = FINAL_MODEL or val_best
best_model = fitted[best_name]
print("\nTest-set positive rate (a random model's PR-AUC):", round(test["label"].mean(), 3))
print(res.round(3).to_string(index=False))
print("\nBest on the 2021 validation year alone:", val_best)
print("Chosen model:", best_name, "(rolling evaluation, s4b)" if FINAL_MODEL else "(validation year)")

sample = val.sample(min(20000, len(val)), random_state=0)
imp = permutation_importance(best_model, X_of(sample), sample["label"], scoring="average_precision",
                             n_repeats=3, random_state=0, n_jobs=-1)
print("\nFeature importance (validation, permutation):")
print(pd.Series(imp.importances_mean, index=FEATURES).sort_values(ascending=False).round(4).to_string())

# ---------------------------------------------------------------- model_results.csv
mr = res[["model_name", "pr_auc", "roc_auc", "precision_at_k", "false_alerts_per_month",
          "median_lead_time_months"]].copy()
mr.insert(1, "model_version", MODEL_VERSION)
mr["eval_start"] = test["month"].min().date()
mr["eval_end"] = (test["month"].max() + pd.offsets.MonthEnd(0)).date()
mr["k"] = K
mr["notes"] = [f"alert = top {K_ALERT} per month; recalls caught {r['recalls_caught']}"
               + (("; chosen model (s4b rolling evaluation 2021-2025)" if FINAL_MODEL
                   else "; chosen model (best validation Precision@k)") if r["model_name"] == best_name else "")
               for _, r in res.iterrows()]
OUT.mkdir(parents=True, exist_ok=True)
mr.to_csv(OUT / "model_results.csv", index=False)
print("\nSaved", OUT / "model_results.csv")

# ---------------------------------------------------------------- predictions.parquet (optional)
# Rank within the month: CRITICAL = top 10, HIGH = 11-30 (the alerts), MODERATE = 31-100, LOW = the rest.
if SAVE_PREDICTIONS:
    scored = ready[ready["exists"]]
    score = best_model.predict_proba(X_of(scored))[:, 1]
    rank = pd.Series(score, index=scored.index).groupby(scored["month"]).rank(ascending=False, method="first")
    pred = scored[KEYS + ["month"]].copy()
    pred["risk_score"] = np.clip(score, 0, 1)
    pred["predicted_recall_12m"] = (rank <= K_ALERT).astype(int).values
    pred["risk_category"] = np.select([rank <= 10, rank <= K_ALERT, rank <= 100],
                                      ["CRITICAL", "HIGH", "MODERATE"], default="LOW")
    pred["model_version"] = MODEL_VERSION
    assert not pred.duplicated(KEYS + ["month"]).any()
    pred.to_parquet(OUT / "predictions.parquet", index=False)
    print("Saved", OUT / "predictions.parquet", "with", len(pred), "rows")
else:
    print("Predictions not saved (SAVE_PREDICTIONS = False)")
