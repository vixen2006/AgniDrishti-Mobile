"""Explainability + MODIS cross-sensor fields (feature router, auto-discovered).

GET /api/sources/{sid}/explain   per-source model explanation (EXPLAIN contract)
GET /api/explain/meta            method string, class medians, generation time

on_startup():
  * merges modis_n / modis_confirm_frac (pipeline.modis_confirm) into the
    shared _state["sources_props"] dicts IN PLACE - the core /api/sources and
    /api/sources/{id} then carry both fields;
  * loads data/processed/explanations.json (pipeline.explain).  If the file is
    missing, explanations are computed on demand through pipeline.explain.
"""
from __future__ import annotations

import json

import pandas as pd
from fastapi import APIRouter, HTTPException

from server.core import PROCESSED, _state

router = APIRouter()


def _load_modis() -> dict:
    p = PROCESSED / "modis_confirm.csv"
    if p.exists():
        df = pd.read_csv(p)
    else:
        src = PROCESSED / "sources_classified.csv"
        cols = pd.read_csv(src, nrows=0).columns
        if "modis_confirm_frac" not in cols:
            return {}
        df = pd.read_csv(src, usecols=["sid", "modis_n", "modis_confirm_frac"])
    return {int(r.sid): (int(r.modis_n) if pd.notna(r.modis_n) else None,
                         round(float(r.modis_confirm_frac), 3)
                         if pd.notna(r.modis_confirm_frac) else None)
            for r in df.itertuples()}


def on_startup() -> None:
    props = _state.get("sources_props") or {}
    modis = _load_modis()
    for sid, p in props.items():
        n, frac = modis.get(sid, (None, None))
        p["modis_n"] = n
        p["modis_confirm_frac"] = frac

    path = PROCESSED / "explanations.json"
    ex = None
    if path.exists():
        try:
            ex = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001 - serve on demand instead
            print(f"[explain] could not read explanations.json: {e}", flush=True)
    _state["explanations"] = ex
    n_ex = len((ex or {}).get("sources", {}))
    print(f"[explain] modis fields merged for {len(modis):,} sources; "
          f"{n_ex:,} precomputed explanations"
          + (f" ({ex['method'][:40]}...)" if ex else " (on-demand mode)"),
          flush=True)


def _meta_only(ex: dict) -> dict:
    return {k: v for k, v in ex.items() if k != "sources"}


@router.get("/api/explain/meta")
def explain_meta():
    ex = _state.get("explanations")
    if ex:
        return _meta_only(ex)
    try:
        from pipeline.explain import prepare
        prep = prepare()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"explanations unavailable: {type(e).__name__}") from e
    return {"generated_at": None, "method": "on-demand (" + prep["attribution"] + ")",
            "model_classes": prep["classes"], "features": prep["features"],
            "base_value": None, "medians": prep["medians"], "n_sources": None}


@router.get("/api/sources/{sid}/explain")
def source_explain(sid: int):
    props = (_state.get("sources_props") or {}).get(sid)
    if props is None:
        raise HTTPException(404, "unknown source")
    ex = (((_state.get("explanations") or {}).get("sources") or {}).get(str(sid)))
    if ex is None:
        try:
            from pipeline.explain import explain_sid
            ex = explain_sid(sid)
        except KeyError as e:
            raise HTTPException(404, "source not in model table") from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, f"explanation unavailable: {type(e).__name__}") from e
    out = dict(ex)
    # the served class / modis fields are whatever the live registry says now
    out["display_cls"] = props.get("cls", out.get("display_cls"))
    if "modis_confirm_frac" in props:
        out["modis_confirm_frac"] = props["modis_confirm_frac"]
        out["modis_n"] = props.get("modis_n")
    return out
