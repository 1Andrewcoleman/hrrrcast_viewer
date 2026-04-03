"""
HRRRCast data fetching via byte-range GRIB2 requests.

Parses .idx files to find byte offsets for individual GRIB2 messages,
then fetches only the needed bytes (~1.5-3MB) instead of full files (~300-500MB).
"""

import tempfile
import requests
import xarray as xr
import numpy as np
import streamlit as st

S3_BASE = "https://noaa-gsl-experimental-pds.s3.amazonaws.com/HRRRCast"


def build_grib_url(date: str, cycle: str, member: str, fhr: int) -> str:
    """Build S3 URL for a GRIB2 file."""
    return f"{S3_BASE}/{date}/{cycle}/hrrrcast.{member}.t{cycle}z.pgrb2.f{fhr:02d}"


def build_idx_url(date: str, cycle: str, member: str, fhr: int) -> str:
    """Build S3 URL for the corresponding .idx file."""
    return f"{build_grib_url(date, cycle, member, fhr)}.idx"


@st.cache_data(ttl=300)
def fetch_idx(date: str, cycle: str, member: str, fhr: int) -> list:
    """Fetch and parse an idx file into a list of records.

    Each record: {msg_num, byte_offset, date, var, level, fcst_type}
    """
    url = build_idx_url(date, cycle, member, fhr)
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()

    records = []
    for line in resp.text.strip().split("\n"):
        parts = line.split(":")
        if len(parts) >= 6:
            records.append({
                "msg_num": int(parts[0]),
                "byte_offset": int(parts[1]),
                "date": parts[2],
                "var": parts[3],
                "level": parts[4],
                "fcst_type": parts[5],
            })
    return records


def find_message_in_idx(idx_records: list, var: str, level: str) -> tuple:
    """Find start_byte and end_byte for the desired variable:level.

    Returns (start_byte, end_byte) where end_byte is None for the last message.
    """
    for i, rec in enumerate(idx_records):
        if rec["var"] == var and rec["level"] == level:
            start_byte = rec["byte_offset"]
            if i + 1 < len(idx_records):
                end_byte = idx_records[i + 1]["byte_offset"] - 1
            else:
                end_byte = None
            return start_byte, end_byte
    raise ValueError(f"Variable {var}:{level} not found in idx")


def _fetch_bytes(url: str, start: int, end: int | None) -> bytes:
    """Fetch a byte range from S3."""
    if end is not None:
        headers = {"Range": f"bytes={start}-{end}"}
    else:
        headers = {"Range": f"bytes={start}-"}
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.content


def _decode_grib_bytes(grib_bytes: bytes) -> xr.DataArray:
    """Decode a single GRIB2 message from raw bytes."""
    with tempfile.NamedTemporaryFile(suffix=".grib2", delete=False) as tmp:
        tmp.write(grib_bytes)
        tmp.flush()
        tmp_path = tmp.name

    ds = xr.open_dataset(
        tmp_path,
        engine="cfgrib",
        backend_kwargs={"indexpath": ""},
    )
    var_name = list(ds.data_vars)[0]
    da = ds[var_name].load()
    ds.close()

    import os
    os.unlink(tmp_path)

    return da


@st.cache_data(ttl=600, max_entries=50)
def fetch_grib_message(
    date: str, cycle: str, member: str, fhr: int, var: str, level: str
) -> dict:
    """Fetch a single GRIB2 variable message via byte-range request.

    Returns a dict with 'values', 'latitude', 'longitude' as numpy arrays
    (serializable for st.cache_data).
    """
    idx_records = fetch_idx(date, cycle, member, fhr)
    start_byte, end_byte = find_message_in_idx(idx_records, var, level)
    grib_url = build_grib_url(date, cycle, member, fhr)
    grib_bytes = _fetch_bytes(grib_url, start_byte, end_byte)
    da = _decode_grib_bytes(grib_bytes)

    result = {"values": da.values}

    if "latitude" in da.coords and "longitude" in da.coords:
        result["latitude"] = da.coords["latitude"].values
        lon = da.coords["longitude"].values
        # Convert 0-360 to -180..180 if needed
        if np.any(lon > 180):
            lon = np.where(lon > 180, lon - 360, lon)
        result["longitude"] = lon
    elif "latitude" in da.dims:
        lat = da.coords.get("latitude", da.coords.get("lat"))
        lon_coord = da.coords.get("longitude", da.coords.get("lon"))
        if lat is not None and lon_coord is not None:
            result["latitude"] = lat.values
            lon = lon_coord.values
            if np.any(lon > 180):
                lon = np.where(lon > 180, lon - 360, lon)
            result["longitude"] = lon

    if "latitude" not in result:
        result["latitude"], result["longitude"] = _compute_hrrr_latlon(
            da.values.shape
        )

    return result


def _compute_hrrr_latlon(shape: tuple) -> tuple:
    """Compute HRRR lat/lon from grid parameters using pyproj as fallback."""
    try:
        from pyproj import Proj
    except ImportError:
        ny, nx = shape
        lat = np.linspace(21.0, 53.0, ny)
        lon = np.linspace(-134.0, -60.0, nx)
        lon2d, lat2d = np.meshgrid(lon, lat)
        return lat2d, lon2d

    nx, ny = 1799, 1059
    dx, dy = 3000.0, 3000.0

    p = Proj(
        proj="lcc",
        lat_1=38.5,
        lat_2=38.5,
        lat_0=38.5,
        lon_0=-97.5,
        R=6371229,
    )

    x0, y0 = p(-122.72, 21.138)

    x = np.arange(nx) * dx + x0
    y = np.arange(ny) * dy + y0

    x2d, y2d = np.meshgrid(x, y)
    lon2d, lat2d = p(x2d, y2d, inverse=True)

    if shape != (ny, nx):
        actual_ny, actual_nx = shape
        lat = np.linspace(lat2d.min(), lat2d.max(), actual_ny)
        lon = np.linspace(lon2d.min(), lon2d.max(), actual_nx)
        lon2d, lat2d = np.meshgrid(lon, lat)

    return lat2d, lon2d


def list_idx_variables(date: str, cycle: str, member: str, fhr: int) -> list:
    """List all variable:level combinations available in an idx file."""
    idx_records = fetch_idx(date, cycle, member, fhr)
    return [f"{r['var']}:{r['level']}" for r in idx_records]
