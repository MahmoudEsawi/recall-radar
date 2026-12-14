"""
s3b: text features from the complaint narratives (CDESCR).

TF-IDF on the complaint text, TruncatedSVD to shrink it, K-Means to group
complaints into failure types, and a Naive Bayes safety classifier that predicts
whether a complaint describes a crash, fire or injury. All text models are fitted
on complaints received up to TRAIN_END only, so no later text leaks into them.

The results are turned into one row per group per month (same key as s3),
using only the last 12 months up to that month:
    text_safety_12m        mean safety probability of the complaints (Naive Bayes)
    danger_share_12m       share of complaints with danger words (fire, smoke, stall...)
    top_cluster_share_12m  share of complaints in the group's most common cluster
                           (high = the complaints describe the same failure)

Run after s3 (it needs monthly_features.parquet for the group list), before s4.
Inputs:  FLAT_CMPL.zip, data/processed/monthly_features.parquet
Outputs: data/processed/text_features.parquet, data/processed/text_clusters.csv
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.naive_bayes import MultinomialNB
from sklearn.preprocessing import normalize

CMPL_PATH = "FLAT_CMPL.zip"
FEATURES_PATH = "data/processed/monthly_features.parquet"
OUT = Path("data/processed")

KEYS = ["make", "model", "model_year", "system"]
TRAIN_END = pd.Timestamp("2020-12-01")   # text models only see complaints up to here (same as s4)
FIT_SAMPLE = 150_000                      # complaints used to fit TF-IDF / SVD / K-Means
N_COMPONENTS = 50
N_CLUSTERS = 12
WINDOW = 12
DANGER = (r"\b(?:fire|smoke|burn|burning|flame|melt|stall|stalled|stalling|lost power|loss of power|"
          r"shut off|shuts off|died while|crash|accident|collision|injur|no brakes|brakes failed|"
          r"brake failure|locked up|steering locked|did not deploy|didn't deploy|sudden)")
SYSTEM_MAP = {  # same map as s2
    "ENGINE AND ENGINE COOLING": "ENGINE",
    "FUEL SYSTEM, GASOLINE": "FUEL/PROPULSION SYSTEM",
    "FUEL SYSTEM, DIESEL": "FUEL/PROPULSION SYSTEM",
    "FUEL SYSTEM, OTHER": "FUEL/PROPULSION SYSTEM",
    "HYBRID PROPULSION SYSTEM": "FUEL/PROPULSION SYSTEM",
    "VISIBILITY": "VISIBILITY/WIPER",
}

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)
pd.set_option("display.max_colwidth", 90)


def clean(s):
    """Same key cleaning as s2: trimmed and uppercase."""
    return s.fillna("").astype(str).str.strip().str.upper()


def unify_system(s):
    s = s.replace(SYSTEM_MAP)
    s = s.mask(s.str.startswith("SERVICE BRAKES"), "SERVICE BRAKES")
    s = s.mask(s.str.startswith("FUEL SYSTEM"), "FUEL/PROPULSION SYSTEM")
    return s


def clean_year(s):
    t = s.fillna("").astype(str).str.strip()
    return pd.to_numeric(t.where(t.str.fullmatch(r"\d{4}")), errors="coerce")


# ---------------------------------------------------------------- the groups and months from s3
grid = pd.read_parquet(FEATURES_PATH, columns=KEYS + ["month"])
for k in ["make", "model", "system"]:
    grid[k] = grid[k].astype(str)
grid["model_year"] = grid["model_year"].astype(int)
grid["month"] = pd.to_datetime(grid["month"])
groups = grid[KEYS].drop_duplicates()
first_month, last_month = grid["month"].min(), grid["month"].max()
print("Groups:", len(groups), "| months:", first_month.date(), "to", last_month.date())

# ---------------------------------------------------------------- complaints of those groups
cols = {0: "CMPLID", 3: "MAKETXT", 4: "MODELTXT", 5: "YEARTXT", 6: "CRASH", 8: "FIRE",
        9: "INJURED", 10: "DEATHS", 11: "COMPDESC", 15: "DATEA", 19: "CDESCR"}
c = pd.read_csv(CMPL_PATH, sep="\t", header=None, usecols=list(cols), encoding="latin-1",
                quoting=3, on_bad_lines="skip", dtype=str).rename(columns=cols)
c["make"] = clean(c["MAKETXT"])
c["model"] = clean(c["MODELTXT"])
c["system"] = unify_system(clean(c["COMPDESC"]).str.split(":").str[0].str.strip())
c["model_year"] = clean_year(c["YEARTXT"])
c["month"] = pd.to_datetime(c["DATEA"], format="%Y%m%d", errors="coerce").dt.to_period("M").dt.to_timestamp()
c = c.dropna(subset=["model_year", "month"])
c = c[(c["month"] >= first_month) & (c["month"] <= last_month)]
c["model_year"] = c["model_year"].astype(int)
c = c.merge(groups, on=KEYS).reset_index(drop=True)
print("Complaints with text in our groups:", len(c))

c["text"] = (c["CDESCR"].fillna("").str.lower()
             .str.replace(r"\*\w+", " ", regex=True))        # NHTSA analyst tags like *TR, *JB
c["safety"] = (c["CRASH"].str.strip().eq("Y") | c["FIRE"].str.strip().eq("Y")
               | (pd.to_numeric(c["INJURED"], errors="coerce").fillna(0) > 0)
               | (pd.to_numeric(c["DEATHS"], errors="coerce").fillna(0) > 0)).astype(int)
c["danger"] = c["text"].str.contains(DANGER, regex=True).astype(int)

is_train = (c["month"] <= TRAIN_END).values
fit_idx = c.index[is_train]
if len(fit_idx) > FIT_SAMPLE:
    fit_idx = pd.Index(np.random.default_rng(0).choice(fit_idx, FIT_SAMPLE, replace=False))
print("Training-period complaints:", int(is_train.sum()), "| used to fit the text models:", len(fit_idx))

# ---------------------------------------------------------------- TF-IDF (fitted on training years only)
vec = TfidfVectorizer(max_features=20000, min_df=5, max_df=0.5, stop_words="english", ngram_range=(1, 2),
                      token_pattern=r"(?u)\b[a-z]{3,}\b", sublinear_tf=True, dtype=np.float32)
vec.fit(c.loc[fit_idx, "text"])
X = vec.transform(c["text"])
print("TF-IDF matrix:", X.shape)

# ---------------------------------------------------------------- Naive Bayes safety classifier
nb = MultinomialNB(alpha=0.5)
nb.fit(X[is_train], c.loc[is_train, "safety"])
c["safety_prob"] = nb.predict_proba(X)[:, 1]
test_like = ~is_train
if test_like.any() and c.loc[test_like, "safety"].nunique() == 2:
    from sklearn.metrics import roc_auc_score
    print("Safety classifier ROC-AUC on complaints after", TRAIN_END.date(), ":",
          round(roc_auc_score(c.loc[test_like, "safety"], c.loc[test_like, "safety_prob"]), 3))

# ---------------------------------------------------------------- SVD + K-Means failure clusters
svd = TruncatedSVD(n_components=N_COMPONENTS, random_state=0).fit(X[fit_idx.values])
Z = normalize(svd.transform(X))
km = KMeans(n_clusters=N_CLUSTERS, n_init=5, random_state=0).fit(Z[fit_idx.values])
c["cluster"] = km.predict(Z)

terms = np.array(vec.get_feature_names_out())
centers = svd.inverse_transform(km.cluster_centers_)
summary = pd.DataFrame({
    "cluster": range(N_CLUSTERS),
    "complaints": np.bincount(c["cluster"], minlength=N_CLUSTERS),
    "safety_share": c.groupby("cluster")["safety"].mean().reindex(range(N_CLUSTERS)).round(3).values,
    "top_terms": [", ".join(terms[np.argsort(-centers[k])[:10]]) for k in range(N_CLUSTERS)],
})
OUT.mkdir(parents=True, exist_ok=True)
summary.to_csv(OUT / "text_clusters.csv", index=False)
print("\nFailure clusters (top words):")
print(summary.to_string(index=False))

# ---------------------------------------------------------------- one row per group per month (last 12 months)
cl_cols = [f"cl{k}" for k in range(N_CLUSTERS)]
monthly = (c.assign(n=1).groupby(KEYS + ["month"])
            .agg(n=("n", "sum"), safety_prob=("safety_prob", "sum"), danger=("danger", "sum")))
clusters = pd.crosstab([c[k] for k in KEYS + ["month"]], c["cluster"]).reindex(columns=range(N_CLUSTERS), fill_value=0)
clusters.columns = cl_cols
monthly = monthly.join(clusters).reset_index()
for k in ["make", "model", "system"]:
    monthly[k] = monthly[k].astype(str)

g = grid.merge(monthly, on=KEYS + ["month"], how="left").sort_values(KEYS + ["month"]).reset_index(drop=True)
num = ["n", "safety_prob", "danger"] + cl_cols
g[num] = g[num].fillna(0)
keys = [g[k] for k in KEYS]
cum = g[num].groupby(keys).cumsum()
roll = cum - cum.groupby(keys).shift(WINDOW).fillna(0)   # sum over the last 12 months, this month included

n12 = roll["n"].replace(0, np.nan)
text = g[KEYS + ["month"]].copy()
text["text_n_12m"] = roll["n"].astype(int)
text["text_safety_12m"] = (roll["safety_prob"] / n12).fillna(0).round(4)
text["danger_share_12m"] = (roll["danger"] / n12).fillna(0).round(4)
text["top_cluster_share_12m"] = (roll[cl_cols].max(axis=1) / n12).fillna(0).round(4)

assert not text.duplicated(KEYS + ["month"]).any()
text.to_parquet(OUT / "text_features.parquet", index=False)
print("\nSaved", OUT / "text_features.parquet", "with", len(text), "rows")
print(text[text["text_n_12m"] > 0].describe().round(3).to_string())
