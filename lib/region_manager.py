"""
Region management — load predefined regions and subset data arrays.

regions.json has two sections: "regions" (broad areas) and "cities" (metro zooms).
Both are flattened into a single lookup dict for data subsetting.
"""

import json
import os

import numpy as np
import streamlit as st

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config")


@st.cache_resource
def _load_raw_regions() -> dict:
    """Load the raw regions.json with sections."""
    path = os.path.join(CONFIG_DIR, "regions.json")
    with open(path) as f:
        return json.load(f)


@st.cache_resource
def load_regions() -> dict:
    """Flatten all sections into a single dict keyed by region/city name."""
    raw = _load_raw_regions()
    flat = {}
    for section in raw.values():
        flat.update(section)
    return flat


def get_region_groups() -> list:
    """Return a list of (group_label, [(key, display_name), ...]) tuples.

    Used by the sidebar to show grouped region selection.
    """
    raw = _load_raw_regions()
    groups = []

    section_labels = {
        "regions": "Regions",
        "cities": "Cities",
    }

    for section_key, label in section_labels.items():
        section = raw.get(section_key, {})
        if section:
            items = [(k, v["name"]) for k, v in section.items()]
            groups.append((label, items))

    return groups


def get_region_names() -> list:
    """Return list of all region keys (regions first, then cities)."""
    raw = _load_raw_regions()
    keys = []
    for section in raw.values():
        keys.extend(section.keys())
    return keys


def get_region_extent(region_key: str) -> tuple:
    """Return (lon_min, lon_max, lat_min, lat_max) including buffer."""
    regions = load_regions()
    r = regions[region_key]
    buf = r.get("buffer_deg", 0.5)
    return (
        r["lon_min"] - buf,
        r["lon_max"] + buf,
        r["lat_min"] - buf,
        r["lat_max"] + buf,
    )


def subset_data_to_region(
    values: np.ndarray,
    latitude: np.ndarray,
    longitude: np.ndarray,
    region_key: str,
) -> tuple:
    """Subset 2D arrays to the region bounding box.

    Args:
        values: 2D data array (ny, nx)
        latitude: 2D latitude array (ny, nx)
        longitude: 2D longitude array (ny, nx)
        region_key: key from regions.json

    Returns:
        (values_sub, lat_sub, lon_sub) — all 2D, clipped to region
    """
    lon_min, lon_max, lat_min, lat_max = get_region_extent(region_key)

    mask = (
        (latitude >= lat_min)
        & (latitude <= lat_max)
        & (longitude >= lon_min)
        & (longitude <= lon_max)
    )

    rows = np.any(mask, axis=1)
    cols = np.any(mask, axis=0)

    if not rows.any() or not cols.any():
        return values, latitude, longitude

    r_start, r_end = np.where(rows)[0][[0, -1]]
    c_start, c_end = np.where(cols)[0][[0, -1]]

    r_start = max(0, r_start - 2)
    r_end = min(values.shape[0] - 1, r_end + 2)
    c_start = max(0, c_start - 2)
    c_end = min(values.shape[1] - 1, c_end + 2)

    return (
        values[r_start : r_end + 1, c_start : c_end + 1],
        latitude[r_start : r_end + 1, c_start : c_end + 1],
        longitude[r_start : r_end + 1, c_start : c_end + 1],
    )
