#!/usr/bin/env python
"""Run the AgniDrishti pipeline stages in order, with timings.

    python scripts/run_pipeline.py                  # everything, download included
    python scripts/run_pipeline.py --skip-download  # archives already in data/raw/firms
    python scripts/run_pipeline.py --from train     # resume at a stage
    python scripts/run_pipeline.py --only live      # one stage (repeatable)
    python scripts/run_pipeline.py --list           # show the stage order

Each stage is `python -m pipeline.<stage>` run from the project root with the
current interpreter, output streamed to the console.  The run stops at the
first failing stage unless --continue-on-error is given; the exit code is that
stage's exit code.  `geo` is skipped with a note when the geoBoundaries files
are absent (they are a 95 MB optional download, see TEAM_SETUP.md).

Sentinel-2 chips (pipeline.chips) are not part of the sequence: they need CDSE
credentials in .env; run `python -m pipeline.chips 60` separately.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STAGES: list[tuple[str, str]] = [
    ("download_firms", "FIRMS annual India archives 2015-2024 (keyless, ~450 MB)"),
    ("fetch_labels", "label datasets: EOG flares, GIHS, Climate TRACE, kilns, GEM"),
    ("build_registry", "cluster 10 y of detections into the source registry"),
    ("train", "train the classifier and classify every source"),
    ("enrich_names", "facility names from GEM + Climate TRACE"),
    ("geo", "state / district per source (geoBoundaries ADM1/ADM2)"),
    ("modis_confirm", "MODIS 1 km cross-sensor confirmation"),
    ("explain", "SHAP explanations for all sources"),
    ("anomalies", "seasonality-aware surge / gone-dark anomalies"),
    ("grap", "NCR kiln activity vs CAQM GRAP Stage-III/IV windows"),
    ("live", "last-24h detections, classification, alerts"),
    ("replay", "peak-season replay snapshot (Nov 2024)"),
]
NAMES = [s for s, _ in STAGES]


def _precheck(stage: str) -> str | None:
    """Reason to skip a stage, or None to run it."""
    if stage == "geo":
        b = ROOT / "data" / "raw" / "boundaries"
        cache = ROOT / "data" / "processed" / "boundaries" / "adm_cache.pkl"
        if not ((b / "IND_ADM1.geojson").exists() and (b / "IND_ADM2.geojson").exists()) \
                and not cache.exists():
            return "geoBoundaries IND_ADM1/IND_ADM2 not in data/raw/boundaries (optional)"
    return None


def run_stage(stage: str, dry_run: bool = False) -> tuple[int, float]:
    cmd = [sys.executable, "-m", f"pipeline.{stage}"]
    print(f"\n=== [{stage}] {' '.join(cmd)}", flush=True)
    if dry_run:
        return 0, 0.0
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT)
    return proc.returncode, time.time() - t0


def select(args: argparse.Namespace) -> list[str]:
    if args.only:
        return [s for s in NAMES if s in set(args.only)]
    lo = NAMES.index(args.from_stage) if args.from_stage else 0
    hi = NAMES.index(args.to_stage) + 1 if args.to_stage else len(NAMES)
    chosen = NAMES[lo:hi]
    skip = set(args.skip or [])
    if args.skip_download:
        skip.add("download_firms")
    return [s for s in chosen if s not in skip]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-download", action="store_true",
                    help="do not run download_firms (archives already present)")
    ap.add_argument("--from", dest="from_stage", choices=NAMES, metavar="STAGE",
                    help="start at this stage")
    ap.add_argument("--to", dest="to_stage", choices=NAMES, metavar="STAGE",
                    help="stop after this stage")
    ap.add_argument("--only", action="append", choices=NAMES, metavar="STAGE",
                    help="run only this stage (repeatable)")
    ap.add_argument("--skip", action="append", choices=NAMES, metavar="STAGE",
                    help="skip this stage (repeatable)")
    ap.add_argument("--continue-on-error", action="store_true",
                    help="keep going after a failing stage")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, run nothing")
    ap.add_argument("--list", action="store_true", help="list stages and exit")
    args = ap.parse_args(argv)

    if args.list:
        for i, (s, d) in enumerate(STAGES, 1):
            print(f"{i:2d}. {s:16s} {d}")
        return 0

    plan = select(args)
    if not plan:
        print("nothing to run", file=sys.stderr)
        return 2
    print(f"AgniDrishti pipeline: {len(plan)} stage(s) -> {', '.join(plan)}")

    results: list[tuple[str, str, float]] = []
    rc_final = 0
    t_all = time.time()
    for stage in plan:
        reason = _precheck(stage)
        if reason:
            print(f"\n=== [{stage}] skipped: {reason}", flush=True)
            results.append((stage, "skipped", 0.0))
            continue
        rc, dt = run_stage(stage, args.dry_run)
        results.append((stage, "ok" if rc == 0 else f"FAILED rc={rc}", dt))
        if rc != 0:
            rc_final = rc_final or rc
            if not args.continue_on_error:
                print(f"\nstage {stage} failed (rc={rc}); stopping. "
                      f"Resume with: python scripts/run_pipeline.py --from {stage}",
                      file=sys.stderr)
                break

    print("\n" + "-" * 60)
    print(f"{'stage':16s} {'result':14s} {'seconds':>9s}")
    for stage, res, dt in results:
        print(f"{stage:16s} {res:14s} {dt:9.1f}")
    print("-" * 60)
    print(f"total {time.time() - t_all:.1f}s; exit {rc_final}")
    return rc_final


if __name__ == "__main__":
    sys.exit(main())
