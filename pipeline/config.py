"""Central configuration for the AgniDrishti pipeline."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# AGNI_DATA_DIR lets a host point at a slimmed-down data tree; the Vercel
# function bundles only the few files the live path reads.
DATA = Path(os.environ["AGNI_DATA_DIR"]) if os.environ.get("AGNI_DATA_DIR") else ROOT / "data"
# AGNI_RAW_DIR moves the download cache off the data tree. A serverless host
# mounts the deployment read-only, so the live feed's cache must live in /tmp.
RAW = Path(os.environ["AGNI_RAW_DIR"]) if os.environ.get("AGNI_RAW_DIR") else DATA / "raw"
RAW_FIRMS = RAW / "firms"
RAW_LABELS = RAW / "labels"
RAW_LIVE = RAW / "live"
PROCESSED = DATA / "processed"

# India bounding box (W, S, E, N)
BBOX = (68.0, 6.0, 97.5, 37.5)

# Aggregation cell size in degrees (~1.1 km at the equator; VIIRS pixel is 375 m,
# so one cell absorbs geolocation jitter across passes)
CELL = 0.01

# Archive years to ingest (VIIRS-SNPP; NOAA-20 added for the years it exists)
YEARS = list(range(2015, 2025))

# A cell enters the registry with at least this many detections across all years
MIN_CELL_DETECTIONS = 15

# Only cells at/above this count act as cluster "cores" (merge with neighbors);
# weaker registry cells attach to an adjacent core component but never bridge.
# Prevents the contiguous agricultural belt from percolating into one source.
CORE_CELL_DETECTIONS = 30

# Any component still larger than this (in cells) is a region, not a facility:
# it gets split into SPLIT_BLOCK x SPLIT_BLOCK cell blocks (0.1 deg ~ 11 km).
MAX_COMPONENT_CELLS = 150
SPLIT_BLOCK = 10

# Background-activity map: cells with fewer than this are "quiet" (new activity there can alert)
BACKGROUND_MIN = 3

# Live (NRT) keyless 24h regional CSVs - no MAP_KEY required
LIVE_SOURCES = {
    "noaa20": "https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-20-viirs-c2/csv/J1_VIIRS_C2_South_Asia_24h.csv",
    "noaa21": "https://firms.modaps.eosdis.nasa.gov/data/active_fire/noaa-21-viirs-c2/csv/J2_VIIRS_C2_South_Asia_24h.csv",
    "snpp": "https://firms.modaps.eosdis.nasa.gov/data/active_fire/suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2_South_Asia_24h.csv",
    "modis": "https://firms.modaps.eosdis.nasa.gov/data/active_fire/modis-c6.1/csv/MODIS_C6_1_South_Asia_24h.csv",
}

ARCHIVE_URL = "https://firms.modaps.eosdis.nasa.gov/data/country/{sensor}/{year}/{sensor}_{year}_India.csv"
ARCHIVE_SENSORS = ["viirs-snpp"]  # candidates for NOAA-20 are probed at download time

CLASSES = ["flare", "heavy_industry", "kiln", "agri_seasonal", "unclassified"]
