"""
NLP & Text Clustering Pipeline (TF-IDF + PCA + K-Means + Safety Filter).
Maintained by Ghadeer.
"""

import argparse
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import silhouette_score
from sklearn.model_selection import train_test_split

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SRC_DIR = Path(__file__).resolve().parent
ML_DIR = SRC_DIR.parent
BASE_DIR = ML_DIR.parent
PROCESSED_DIR = BASE_DIR / "data" / "processed"
ARTIFACTS_DIR = ML_DIR / "artifacts"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

COMPLAINTS_PARQUET = PROCESSED_DIR / "real_nhtsa_sample_complaints.parquet"
MONTHLY_PARQUET = PROCESSED_DIR / "real_vehicle_monthly_metrics.parquet"

# Output files (record-level go into processed/, aggregate goes into processed/)
CLUSTERING_OUT = PROCESSED_DIR / "clustering_output.csv"
SAFETY_OUT = PROCESSED_DIR / "safety_classifier_output.csv"
TEXT_FEATURES_OUT = PROCESSED_DIR / "text_features.csv"

# ---------------------------------------------------------------------------
# 1. Load + prep
# ---------------------------------------------------------------------------
def load_complaints() -> pd.DataFrame:
    if not COMPLAINTS_PARQUET.exists():
        raise FileNotFoundError(
            f"Missing {COMPLAINTS_PARQUET}. Run build_sample_dataset.py first."
        )
    df = pd.read_parquet(COMPLAINTS_PARQUET)
    print(f"Loaded {len(df)} complaint records from {COMPLAINTS_PARQUET}")

    # ----- text column: prefer 'summary', fall back to components -----
    if "summary" in df.columns:
        df["text"] = df["summary"].fillna("").astype(str)
    else:
        df["text"] = ""

    # If summary is basically empty, use components as text
    empty = df["text"].str.strip().str.len() < 3
    if empty.any() and "components" in df.columns:
        df.loc[empty, "text"] = df.loc[empty, "components"].fillna("").astype(str)
    print(f"  Text column built. Empty texts: {(df['text'].str.len() < 3).sum()}")

    # ----- group identifier -----
    df["primary_comp"] = (
        df["components"].fillna("").astype(str)
        .str.split(",").str[0].str.strip().str.upper()
    )
    df["make"] = df["make"].astype(str).str.upper()
    df["model"] = df["model"].astype(str).str.upper()
    df["year"] = df["year"].astype("Int64")

    # ----- month identifier (consistent YYYY-MM) -----
    if "month" in df.columns and df["month"].notna().any():
        df["month"] = df["month"].astype(str)
    else:
        df["date_filed"] = pd.to_datetime(df["date_filed"], errors="coerce")
        df["month"] = df["date_filed"].dt.to_period("M").astype(str)

    df = df[df["month"].isin(["NaT", "nan", ""]) == False].copy()
    df = df[df["month"].notna()].copy()

    # ----- safety label from real observed outcomes -----
    # crash, fire, injuries, deaths are on every complaint record.
    # We define a record as "safety-relevant" if ANY of these occurred.
    for col in ["crash", "fire", "injuries", "deaths"]:
        if col not in df.columns:
            df[col] = 0
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)

    df["safety_label"] = (
        (df["crash"] > 0)
        | (df["fire"] > 0)
        | (df["injuries"] > 0)
        | (df["deaths"] > 0)
    ).astype(int)
    print(f"  Safety label positive rate: {df['safety_label'].mean():.3f} "
          f"({df['safety_label'].sum()} / {len(df)})")

    # ----- drop exact duplicate texts within the same group-month -----
    before = len(df)
    df = df.drop_duplicates(subset=["make", "model", "year", "primary_comp", "month", "text"])
    print(f"  Dropped {before - len(df)} duplicate rows -> {len(df)} records remain.")

    # ----- drop empty texts after dedup -----
    df = df[df["text"].str.len() >= 3].copy()
    print(f"  {len(df)} records with usable text remain.")

    df = df.reset_index(drop=True)
    df["record_id"] = np.arange(len(df))
    return df


# ---------------------------------------------------------------------------
# 2. Clustering
# ---------------------------------------------------------------------------
def run_clustering(df, k_range=(3, 4, 5, 6, 7, 8, 10, 12)):
    texts = df["text"].tolist()

    vectorizer = TfidfVectorizer(
        max_features=5000,
        stop_words="english",
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
    )
    X_tfidf = vectorizer.fit_transform(texts)
    print(f"TF-IDF matrix: {X_tfidf.shape}")

    n_components = min(50, max(2, X_tfidf.shape[1] - 1))
    svd = TruncatedSVD(n_components=n_components, random_state=42)
    X_reduced = svd.fit_transform(X_tfidf)
    print(f"SVD reduced to {X_reduced.shape} "
          f"(explained var: {svd.explained_variance_ratio_.sum():.3f})")

    # Pick k by silhouette score
    best_k, best_score, best_labels = None, -1.0, None
    sample_size = min(5000, len(texts))
    for k in k_range:
        if k >= len(texts):
            continue
        km = KMeans(n_clusters=k, random_state=42, n_init=10)
        labels = km.fit_predict(X_reduced)
        score = silhouette_score(
            X_reduced,
            labels,
            sample_size=sample_size,
            random_state=42,
        )
        print(f"  k={k:2d}  silhouette={score:.4f}")
        if score > best_score:
            best_score, best_k, best_labels = score, k, labels

    print(f"Selected k={best_k} (silhouette={best_score:.4f})")

    # Refit final model with chosen k
    kmeans = KMeans(n_clusters=best_k, random_state=42, n_init=10)
    final_labels = kmeans.fit_predict(X_reduced)

    df = df.copy()
    df["cluster"] = final_labels

    # Top terms per cluster (for documentation / sanity)
    feature_names = np.array(vectorizer.get_feature_names_out())
    cluster_terms = {}
    for c in range(best_k):
        center = kmeans.cluster_centers_[c]
        # map center back to tfidf feature space
        contrib = center @ svd.components_
        top_idx = np.argsort(contrib)[::-1][:10]
        cluster_terms[c] = feature_names[top_idx].tolist()

    artifacts = {
        "vectorizer": vectorizer,
        "svd": svd,
        "kmeans": kmeans,
        "cluster_terms": cluster_terms,
        "best_k": best_k,
    }
    return df, artifacts


# ---------------------------------------------------------------------------
# 3. Safety classifier
# ---------------------------------------------------------------------------
def train_safety_classifier(df):
    texts = df["text"].fillna("").astype(str)
    y = df["safety_label"].values

    if y.sum() == 0 or y.sum() == len(y):
        print("[!] Safety label is single-class; skipping classifier.")
        df = df.copy()
        df["safety_pred"] = int(y[0]) if len(y) else 0
        df["safety_prob"] = float(y.mean()) if len(y) else 0.0
        return df, None

    vec = TfidfVectorizer(
        max_features=3000,
        stop_words="english",
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
    )
    X = vec.fit_transform(texts)

    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    clf = LogisticRegression(
        max_iter=1000, class_weight="balanced", random_state=42
    )
    clf.fit(X_tr, y_tr)

    train_acc = clf.score(X_tr, y_tr)
    test_acc = clf.score(X_te, y_te)
    print(f"Safety classifier trained. train_acc={train_acc:.4f} test_acc={test_acc:.4f}")
    print(f"  (baseline = {max(y_tr.mean(), 1 - y_tr.mean()):.4f})")

    # Probabilities on all records
    probs = clf.predict_proba(X)[:, 1]
    preds = (probs >= 0.5).astype(int)

    df = df.copy()
    df["safety_pred"] = preds
    df["safety_prob"] = probs

    return df, vec, clf, {"train_acc": train_acc, "test_acc": test_acc}


# ---------------------------------------------------------------------------
# 4. Group-month aggregation (MAIN OUTPUT)
# ---------------------------------------------------------------------------
def build_text_features(df, best_k):
    gcols = ["make", "model", "year", "primary_comp", "month"]

    # Base counts
    agg = df.groupby(gcols, dropna=False).agg(
        n_records=("record_id", "count"),
        safety_pred_count=("safety_pred", "sum"),
        safety_prob_mean=("safety_prob", "mean"),
        safety_prob_max=("safety_prob", "max"),
    ).reset_index()

    # Cluster counts
    cluster_counts = (
        df.groupby(gcols + ["cluster"], dropna=False)
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )
    cluster_counts.columns = (
        gcols
        + [f"cluster_{int(c)}_count" for c in cluster_counts.columns[len(gcols):]]
    )
    # Ensure all k columns exist even if a cluster didn't appear in a group
    for c in range(best_k):
        col = f"cluster_{c}_count"
        if col not in cluster_counts.columns:
            cluster_counts[col] = 0

    agg = agg.merge(cluster_counts, on=gcols, how="left")

    # Cluster distribution (proportions)
    for c in range(best_k):
        agg[f"cluster_{c}_pct"] = (
            agg[f"cluster_{c}_count"] / agg["n_records"].replace(0, np.nan)
        ).fillna(0.0)

    # Derived safe stats
    agg["safety_pred_pct"] = (
        agg["safety_pred_count"] / agg["n_records"].replace(0, np.nan)
    ).fillna(0.0)

    # Safety outcome totals (real observed)
    outcome = df.groupby(gcols, dropna=False).agg(
        crash_total=("crash", "sum"),
        fire_total=("fire", "sum"),
        injury_total=("injuries", "sum"),
        death_total=("deaths", "sum"),
    ).reset_index()
    agg = agg.merge(outcome, on=gcols, how="left")

    # Sort and finalize
    agg = agg.sort_values(gcols).reset_index(drop=True)

    # Cast to numeric where needed
    numeric_cols = [c for c in agg.columns if c not in gcols]
    for c in numeric_cols:
        agg[c] = pd.to_numeric(agg[c], errors="coerce").fillna(0)

    return agg


# ---------------------------------------------------------------------------
# 5. Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="RecallRadar NLP pipeline")
    parser.add_argument("--k", type=int, default=None,
                        help="Force number of clusters (default: auto-select)")
    args = parser.parse_args()

    print("=" * 60)
    print("Step 1/4: Loading complaints")
    print("=" * 60)
    df = load_complaints()
    if len(df) == 0:
        raise SystemExit("No usable complaint records.")

    print("\n" + "=" * 60)
    print("Step 2/4: Clustering")
    print("=" * 60)
    if args.k:
        k_range = (args.k,)
    else:
        k_range = (3, 4, 5, 6, 7, 8, 10, 12)
    df, art = run_clustering(df, k_range=k_range)
    best_k = art["best_k"]

    # Save clustering output (record level)
    clustering_cols = ["record_id", "make", "model", "year", "primary_comp",
                       "month", "cluster", "text"]
    df[clustering_cols].to_csv(CLUSTERING_OUT, index=False)
    print(f"Wrote {CLUSTERING_OUT} ({len(df)} rows)")

    print("\n" + "=" * 60)
    print("Step 3/4: Safety classifier")
    print("=" * 60)
    result = train_safety_classifier(df)
    df = result[0]
    if len(result) == 4:
        _, safety_vec, safety_clf, metrics = result
        joblib.dump(safety_vec, ARTIFACTS_DIR / "safety_vectorizer.joblib")
        joblib.dump(safety_clf, ARTIFACTS_DIR / "safety_classifier.joblib")

    safety_cols = ["record_id", "make", "model", "year", "primary_comp",
                   "month", "safety_label", "safety_pred", "safety_prob", "text"]
    df[safety_cols].to_csv(SAFETY_OUT, index=False)
    print(f"Wrote {SAFETY_OUT} ({len(df)} rows)")

    print("\n" + "=" * 60)
    print("Step 4/4: Aggregation")
    print("=" * 60)
    features = build_text_features(df, best_k)
    features.to_csv(TEXT_FEATURES_OUT, index=False)
    print(f"Wrote {TEXT_FEATURES_OUT} ({len(features)} rows, "
          f"{len(features.columns)} cols)")

    # Save artifacts
    joblib.dump(art["vectorizer"], ARTIFACTS_DIR / "clustering_vectorizer.joblib")
    joblib.dump(art["svd"], ARTIFACTS_DIR / "clustering_svd.joblib")
    joblib.dump(art["kmeans"], ARTIFACTS_DIR / "clustering_kmeans.joblib")
    with open(ARTIFACTS_DIR / "cluster_top_terms.txt", "w") as f:
        for c, terms in art["cluster_terms"].items():
            f.write(f"Cluster {c}: {', '.join(terms)}\n")

    # ---------- VALIDATION ----------
    print("\n" + "=" * 60)
    print("VALIDATION")
    print("=" * 60)

    # 1. No duplicate group-month rows
    key_cols = ["make", "model", "year", "primary_comp", "month"]
    dups = features.duplicated(subset=key_cols).sum()
    print(f"Duplicate group-month rows: {dups}")

    # 2. No missing values in numeric features
    num_cols = [c for c in features.columns if c not in key_cols]
    nulls = features[num_cols].isna().sum().sum()
    print(f"Null values in numeric features: {nulls}")

    # 3. Every (group, month) from complaints is in features
    src_keys = df[key_cols].drop_duplicates()
    missing = src_keys.merge(features[key_cols], on=key_cols, how="left", indicator=True)
    missing = missing[missing["_merge"] == "left_only"]
    print(f"Group-month combos missing from text_features: {len(missing)}")

    # 4. Reload check
    reloaded = pd.read_csv(TEXT_FEATURES_OUT)
    print(f"Reloaded text_features.csv: {reloaded.shape}")

    # 5. Compatibility with monthly parquet
    if MONTHLY_PARQUET.exists():
        monthly = pd.read_parquet(MONTHLY_PARQUET)
        overlap = monthly.merge(
            reloaded, on=["make", "model", "year", "primary_comp", "month"], how="inner"
        )
        print(f"Rows overlapping with {MONTHLY_PARQUET.name}: {len(overlap)} "
              f"/ {len(monthly)}")

    print(f"\nGroups processed: {features[key_cols].drop_duplicates().shape[0]}")
    print(f"Months represented: {features['month'].nunique()}")
    print("\nDone.")


if __name__ == "__main__":
    main()
