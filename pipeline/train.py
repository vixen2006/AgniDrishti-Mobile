"""Label sources from external registries, train the classifier, classify everything.

Labels come from data/raw/labels/labels_points.csv (built by pipeline.fetch_labels):
flare (EOG catalog), heavy_industry (GIHS / Climate TRACE), kiln (if available).
Agricultural/seasonal training examples use distant supervision: strongly
seasonal, low-persistence sources far from any industrial label.

The model deliberately uses ONLY temporal/radiative/geometric features -- no
FIRMS 'type' attribute -- so the claim "classified from temporal signature"
holds cleanly; type2_frac is kept as an independent sanity check, not an input.

Writes: data/processed/sources_classified.csv, metrics.json, model.pkl
Usage: python -m pipeline.train
"""
import json
import pickle
import sys
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.neighbors import BallTree
from pipeline.config import PROCESSED, RAW_LABELS

FEATURES = ["log_n", "years_active", "months_per_year", "night_frac",
            "log_frp_mean", "log_frp_max", "dets_per_ym", "area_cells",
            "season_top2", "season_entropy"]
LABEL_JOIN_KM = 1.5
EARTH_KM = 6371.0
MIN_CONFIDENCE = 0.5


def build_features(src: pd.DataFrame) -> pd.DataFrame:
    src = src.copy()
    src["log_n"] = np.log10(src.n)
    src["log_frp_mean"] = np.log1p(src.frp_mean)
    src["log_frp_max"] = np.log1p(src.frp_max)
    return src


def join_labels(src: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    """Attach the nearest label point within LABEL_JOIN_KM to each source."""
    tree = BallTree(np.radians(src[["lat", "lon"]].values), metric="haversine")
    dist, idx = tree.query(np.radians(labels[["lat", "lon"]].values), k=1)
    dist_km = dist[:, 0] * EARTH_KM
    hits = pd.DataFrame({
        "sid_pos": idx[:, 0], "dist_km": dist_km,
        "category": labels.category.values, "subtype": labels.subtype.values,
        "name": labels.name.values, "source_dataset": labels.source_dataset.values,
    })
    hits = hits[hits.dist_km <= LABEL_JOIN_KM].sort_values("dist_km")
    hits = hits.drop_duplicates("sid_pos", keep="first")

    src = src.copy()
    for col in ("label", "subtype", "name", "label_source"):
        src[col] = None
    src["label_dist_km"] = np.nan
    pos = hits.sid_pos.values
    src.iloc[pos, src.columns.get_loc("label")] = hits.category.values
    src.iloc[pos, src.columns.get_loc("subtype")] = hits.subtype.values
    src.iloc[pos, src.columns.get_loc("name")] = hits.name.values
    src.iloc[pos, src.columns.get_loc("label_source")] = hits.source_dataset.values
    src.iloc[pos, src.columns.get_loc("label_dist_km")] = hits.dist_km.values
    return src


def add_weak_agri(src: pd.DataFrame, cap_ratio: float = 3.0) -> pd.DataFrame:
    """Distant supervision for the seasonal-agricultural class."""
    n_ind = (src.label.notna()).sum()
    cand = src[(src.label.isna())
               & (src.season_top2 > 0.65)
               & (src.months_per_year <= 4.5)
               & (src.night_frac < 0.9)]
    cap = int(max(200, cap_ratio * max(n_ind, 1)))
    take = cand.sample(n=min(len(cand), cap), random_state=42)
    src = src.copy()
    src.loc[take.index, "label"] = "agri_seasonal"
    src.loc[take.index, "label_source"] = "distant-supervision"
    return src


def main() -> None:
    src = pd.read_csv(PROCESSED / "sources.csv")
    src = build_features(src)

    labels_path = RAW_LABELS / "labels_points.csv"
    if not labels_path.exists():
        sys.exit("labels_points.csv missing - run pipeline.fetch_labels first")
    labels = pd.read_csv(labels_path)
    labels = labels.dropna(subset=["lat", "lon", "category"])
    print(f"label points: {len(labels):,} "
          f"({labels.category.value_counts().to_dict()})", flush=True)

    src = join_labels(src, labels)
    matched = src.label.notna().sum()
    print(f"sources matched to a label within {LABEL_JOIN_KM} km: {matched:,} "
          f"({src[src.label.notna()].label.value_counts().to_dict()})", flush=True)

    src = add_weak_agri(src)

    # The MODEL is deliberately binary: persistent-industrial vs seasonal
    # combustion. At VIIRS granularity, kiln-site activity (day-only, ~3
    # months/yr open burning) is indistinguishable from field burning on
    # temporal features -- measured, not assumed -- so kiln and flare become
    # LABEL-DERIVED display overlays (external registries are ground truth)
    # rather than model classes the holdout would rightly flunk.
    model_target = {"flare": "persistent_industrial",
                    "heavy_industry": "persistent_industrial",
                    "agri_seasonal": "seasonal_combustion"}
    train_df = src[src.label.map(model_target).notna()].copy()
    train_df["target"] = train_df.label.map(model_target)
    print(f"training set: {len(train_df):,} "
          f"({train_df.target.value_counts().to_dict()}); "
          f"kiln-labeled sources held out as overlay", flush=True)

    X = train_df[FEATURES].values
    y = train_df.target.values
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42,
                                          stratify=y)
    clf = HistGradientBoostingClassifier(max_iter=400, learning_rate=0.08,
                                         early_stopping=True, random_state=42)
    clf.fit(Xtr, ytr)

    ypred = clf.predict(Xte)
    report = classification_report(yte, ypred, output_dict=True, zero_division=0)
    cm = confusion_matrix(yte, ypred, labels=clf.classes_).tolist()
    print(classification_report(yte, ypred, zero_division=0), flush=True)

    proba = clf.predict_proba(src[FEATURES].values)
    pred_idx = proba.argmax(axis=1)
    model_cls = clf.classes_[pred_idx]
    src["confidence"] = proba.max(axis=1).round(3)
    # display class: model prediction mapped onto the public contract...
    src["cls"] = np.where(model_cls == "persistent_industrial",
                          "heavy_industry", "agri_seasonal")
    src.loc[src.confidence < MIN_CONFIDENCE, "cls"] = "unclassified"
    # ...but an external label always beats the prediction
    ext = src.label.notna() & (src.label_source != "distant-supervision")
    src.loc[ext, "cls"] = src.loc[ext, "label"]
    src.loc[ext, "confidence"] = 1.0

    # independent comparison against FIRMS' own static-source 'type' attribute:
    # persistent-industrial should agree with it; kiln sites are the measured
    # gap (FIRMS types their day-burning activity as vegetation fire)
    hf = src.cls.isin(["flare", "heavy_industry"])
    kiln = src.cls == "kiln"
    sanity = {
        "persistent_industrial_median_type2_frac":
            float(src.loc[hf, "type2_frac"].median()),
        "agri_median_type2_frac": float(
            src.loc[src.cls == "agri_seasonal", "type2_frac"].median()),
        "kiln_sites_total": int(kiln.sum()),
        "kiln_sites_firms_types_as_vegetation": int(
            (src.loc[kiln, "type2_frac"].fillna(0) <= 0.5).sum()),
    }
    print(f"sanity vs FIRMS type attribute: {sanity}", flush=True)

    src.to_csv(PROCESSED / "sources_classified.csv", index=False)
    with open(PROCESSED / "model.pkl", "wb") as f:
        pickle.dump({"model": clf, "features": FEATURES}, f)
    metrics = {
        "holdout_report": report, "confusion_matrix": cm,
        "classes": clf.classes_.tolist(), "n_train": int(len(train_df)),
        "n_sources": int(len(src)),
        "by_class": src.cls.value_counts().to_dict(),
        "sanity_type2": sanity,
        "features": FEATURES,
    }
    (PROCESSED / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(f"classified {len(src):,} sources: {metrics['by_class']}", flush=True)


if __name__ == "__main__":
    main()
