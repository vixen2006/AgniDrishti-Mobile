"""Per-source explanations for the classifier (EXPLAIN contract).

The served model (data/processed/model.pkl) is a binary
HistGradientBoostingClassifier: persistent_industrial vs seasonal_combustion,
trained on 10 temporal/radiative/geometric features (no FIRMS 'type').
Flare / kiln / heavy_industry display classes come from external registry
labels layered on top ("label_override": true), so an explanation always says
what the MODEL thought and whether a label overrode it.

Method (recorded in the "method" string of every payload):
  * primary  - SHAP TreeExplainer on the trained model, exact tree-path
               attribution in log-odds units.  Contributions are signed toward
               persistent_industrial (positive) vs seasonal_combustion
               (negative); base_value + sum(contributions) = model logit.
  * fallback - if shap is not importable: per-feature counterfactual.  Each
               feature is replaced, one at a time, by the OPPOSITE class's
               training median and the change in P(persistent_industrial) is
               the contribution (probability units, not additive).

top_reasons quote the source's own value and the class medians of the
training set (external flare/heavy_industry labels vs distant-supervision
agri labels; kiln labels were held out of training and are not in either).

Writes data/processed/explanations.json:
  {"generated_at", "method", "model_classes", "features", "base_value",
   "medians": {"persistent_industrial": {...}, "seasonal_combustion": {...}},
   "n_sources", "sources": {"<sid>": <payload served by /api/sources/{id}/explain>}}
Usage: python -m pipeline.explain
"""
from __future__ import annotations

import json
import pickle
import threading
import time

import numpy as np
import pandas as pd

from pipeline.config import PROCESSED

MODEL_PATH = PROCESSED / "model.pkl"
OUT_PATH = PROCESSED / "explanations.json"
INDUSTRIAL = "persistent_industrial"
SEASONAL = "seasonal_combustion"
EXTERNAL_INDUSTRIAL_LABELS = ("flare", "heavy_industry")
MAX_ENTROPY = float(np.log(12))

# model feature -> raw registry column shown to humans
DISPLAY_COL = {"log_n": "n", "log_frp_mean": "frp_mean", "log_frp_max": "frp_max"}


def _pct(x): return f"{x:.0%}"
def _int(x): return f"{x:,.0f}"
def _f1(x): return f"{x:.1f}"
def _f2(x): return f"{x:.2f}"


# feature -> (phrase with {v}, formatter)
PHRASES = {
    "months_per_year": ("Active {v} of 12 months per year", _f1),
    "night_frac": ("{v} of detections are at night", _pct),
    "log_n": ("{v} detections across 2015-2024", _int),
    "years_active": ("Seen in {v} of 10 archive years", _int),
    "log_frp_mean": ("Mean fire radiative power {v} MW", _f1),
    "log_frp_max": ("Peak fire radiative power {v} MW", _f1),
    "dets_per_ym": ("{v} detections per active month", _f1),
    "area_cells": ("Footprint of {v} registry cells of ~1 km", _int),
    "season_top2": ("{v} of detections fall in its two busiest calendar months", _pct),
    "season_entropy": (f"Month-to-month spread (entropy) {{v}} of a maximum "
                       f"{MAX_ENTROPY:.2f}", _f2),
}


# ----------------------------------------------------------------- loading --
def display_col(feature: str) -> str:
    return DISPLAY_COL.get(feature, feature)


def class_medians(src: pd.DataFrame, features: list[str]) -> dict:
    """Training-set medians per class, for both display and model columns."""
    ext = src.label_source.notna() & (src.label_source != "distant-supervision")
    ind = src[ext & src.label.isin(EXTERNAL_INDUSTRIAL_LABELS)]
    sea = src[src.label == "agri_seasonal"]
    cols = sorted({display_col(f) for f in features} | set(features))
    out = {}
    for name, df in ((INDUSTRIAL, ind), (SEASONAL, sea)):
        out[name] = {c: float(df[c].median()) for c in cols}
        out[name]["_n_rows"] = int(len(df))
    return out


def _proba_industrial(clf, X: np.ndarray) -> np.ndarray:
    idx = list(clf.classes_).index(INDUSTRIAL)
    return clf.predict_proba(X)[:, idx]


# ------------------------------------------------------------ attribution --
def shap_contributions(clf, X: np.ndarray):
    """(contribs toward industrial, base_value, method) via SHAP TreeExplainer."""
    import shap  # noqa: WPS433 - optional dependency

    ex = shap.TreeExplainer(clf)
    sv = ex.shap_values(X)
    if isinstance(sv, list):
        sv = sv[-1]
    sv = np.asarray(sv)
    if sv.ndim == 3:
        sv = sv[:, :, -1]
    base = float(np.asarray(ex.expected_value).ravel()[-1])
    # HGB raw margin = log-odds of classes_[1]; flip when that is the seasonal class
    sign = 1.0 if list(clf.classes_).index(INDUSTRIAL) == 1 else -1.0
    method = (f"SHAP TreeExplainer (shap {shap.__version__}) on the "
              "HistGradientBoosting model; contribution = exact tree-path "
              "attribution in log-odds toward persistent_industrial (+) vs "
              "seasonal_combustion (-); base_value + sum(contributions) = model logit")
    return sign * sv, sign * base, method


def counterfactual_contributions(clf, X: np.ndarray, features: list[str],
                                 medians: dict):
    """Fallback without shap: swap one feature at a time for the opposite
    class's training median and record the shift in P(industrial)."""
    p0 = _proba_industrial(clf, X)
    pred_ind = p0 >= 0.5
    out = np.zeros_like(X, dtype=float)
    for j, f in enumerate(features):
        Xc = X.copy()
        Xc[:, j] = np.where(pred_ind, medians[SEASONAL][f], medians[INDUSTRIAL][f])
        out[:, j] = p0 - _proba_industrial(clf, Xc)
    method = ("Per-feature counterfactual on the HistGradientBoosting model "
              "(shap not installed): each feature replaced by the opposite "
              "class's training median; contribution = resulting change in "
              "P(persistent_industrial), probability units (not additive)")
    return out, None, method


# ---------------------------------------------------------------- payload --
def reason_sentence(feature: str, raw_value: float, medians: dict, direction: str) -> str:
    phrase, fmt = PHRASES.get(feature, (feature + " = {v}", _f2))
    col = display_col(feature)
    mi, ms = medians[INDUSTRIAL][col], medians[SEASONAL][col]
    return (f"{phrase.format(v=fmt(raw_value))} (industrial sources median "
            f"{fmt(mi)}, seasonal median {fmt(ms)}) - pushes toward {direction}.")


def build_payload(row, features: list[str], x: np.ndarray, contrib: np.ndarray,
                  base, p_ind: float, method: str, classes: list[str],
                  medians: dict, modis: dict | None) -> dict:
    predicted = INDUSTRIAL if p_ind >= 0.5 else SEASONAL
    order = np.argsort(-np.abs(contrib))
    contributions = []
    for j in order:
        c = float(contrib[j])
        contributions.append({
            "feature": features[j],
            "value": round(float(x[j]), 4),
            "contribution": round(c, 4),
            "direction": "industrial" if c >= 0 else "seasonal",
        })
    reasons = []
    for j in order[:3]:
        raw = float(getattr(row, display_col(features[j])))
        direction = "industrial" if contrib[j] >= 0 else "seasonal"
        reasons.append(reason_sentence(features[j], raw, medians, direction))

    label_source = row.label_source if isinstance(row.label_source, str) else None
    override = bool(label_source and label_source != "distant-supervision")
    p_ind = float(p_ind)
    payload = {
        "sid": int(row.sid),
        "method": method,
        "model_classes": list(classes),
        "predicted": predicted,
        "proba": {INDUSTRIAL: round(p_ind, 4), SEASONAL: round(1.0 - p_ind, 4)},
        "display_cls": row.cls,
        "label_override": override,
        "label_source": label_source,
        "base_value": None if base is None else round(float(base), 4),
        "logit_industrial": None if base is None
                            else round(float(base + contrib.sum()), 4),
        "contributions": contributions,
        "top_reasons": reasons,
        "modis_n": None if modis is None else int(modis["modis_n"]),
        "modis_confirm_frac": (None if modis is None
                               else round(float(modis["modis_confirm_frac"]), 4)),
    }
    return payload


# ------------------------------------------------------------- orchestration -
_prep_lock = threading.Lock()
_prep: dict = {}


def prepare(force: bool = False) -> dict:
    """Load model + registry + medians once (cached for on-demand use)."""
    with _prep_lock:
        if _prep and not force:
            return _prep
        with open(MODEL_PATH, "rb") as f:
            bundle = pickle.load(f)
        clf, features = bundle["model"], list(bundle["features"])
        src = pd.read_csv(PROCESSED / "sources_classified.csv")
        modis = {}
        mpath = PROCESSED / "modis_confirm.csv"
        if mpath.exists():
            m = pd.read_csv(mpath)
            modis = {int(r.sid): {"modis_n": r.modis_n,
                                  "modis_confirm_frac": r.modis_confirm_frac}
                     for r in m.itertuples()}
        elif "modis_confirm_frac" in src.columns:
            modis = {int(r.sid): {"modis_n": r.modis_n,
                                  "modis_confirm_frac": r.modis_confirm_frac}
                     for r in src.itertuples()}
        try:
            import shap  # noqa: F401,WPS433
            attribution = "shap"
        except ImportError:
            attribution = "counterfactual"
        _prep.update({
            "clf": clf, "features": features, "src": src,
            "medians": class_medians(src, features), "modis": modis,
            "attribution": attribution,
            "classes": [str(c) for c in clf.classes_],
        })
        return _prep


def explain_rows(prep: dict, idx: np.ndarray) -> tuple[list[dict], dict]:
    """Payloads for the given positional rows of prep['src']."""
    clf, features, src = prep["clf"], prep["features"], prep["src"]
    sub = src.iloc[idx]
    X = sub[features].values.astype(np.float64)
    if prep["attribution"] == "shap":
        contrib, base, method = shap_contributions(clf, X)
    else:
        contrib, base, method = counterfactual_contributions(clf, X, features,
                                                             prep["medians"])
    p_ind = _proba_industrial(clf, X)
    payloads = [
        build_payload(row, features, X[i], contrib[i], base, p_ind[i], method,
                      prep["classes"], prep["medians"],
                      prep["modis"].get(int(row.sid)))
        for i, row in enumerate(sub.itertuples(index=False))
    ]
    return payloads, {"method": method, "base_value": base}


def explain_sid(sid: int) -> dict:
    """On-demand explanation for one source (used by the server when the
    precomputed file is missing)."""
    prep = prepare()
    pos = np.flatnonzero(prep["src"].sid.values == sid)
    if not len(pos):
        raise KeyError(sid)
    payloads, _ = explain_rows(prep, pos)
    return payloads[0]


def main() -> None:
    t0 = time.time()
    prep = prepare(force=True)
    src = prep["src"]
    payloads, info = explain_rows(prep, np.arange(len(src)))
    doc = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": info["method"],
        "model_classes": prep["classes"],
        "features": prep["features"],
        "base_value": None if info["base_value"] is None else round(float(info["base_value"]), 4),
        "medians": prep["medians"],
        "n_sources": len(payloads),
        "sources": {str(p["sid"]): p for p in payloads},
    }
    OUT_PATH.write_text(json.dumps(doc, separators=(",", ":")))

    # --- summary for the run log -------------------------------------------
    pred = pd.Series({p["sid"]: p["predicted"] for p in payloads})
    disp = src.set_index("sid").cls
    xt = pd.crosstab(disp.reindex(pred.index), pred)
    print(f"method: {info['method']}", flush=True)
    print(f"base_value (log-odds toward industrial): {info['base_value']}", flush=True)
    print("display class vs model prediction:\n" + xt.to_string(), flush=True)
    if info["base_value"] is not None:
        # additivity check: base + sum(contribs) must reproduce the logit
        P = np.array([p["proba"][INDUSTRIAL] for p in payloads])
        L = np.array([p["logit_industrial"] for p in payloads])
        err = float(np.abs(1 / (1 + np.exp(-L)) - P).max())
        print(f"additivity check: max |sigmoid(base+sum) - proba| = {err:.2e}", flush=True)
    size_mb = OUT_PATH.stat().st_size / 1e6
    print(f"wrote {OUT_PATH.name} ({len(payloads):,} sources, {size_mb:.1f} MB) "
          f"in {time.time() - t0:.1f}s", flush=True)
    ex80 = doc["sources"].get("80")
    if ex80:
        print("sid 80:", ex80["display_cls"], ex80["predicted"], ex80["proba"], flush=True)
        for r in ex80["top_reasons"]:
            print("  -", r, flush=True)


if __name__ == "__main__":
    main()
