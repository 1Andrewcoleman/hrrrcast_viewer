"""
HRRRCast run detection — find the latest complete (or in-progress) run.

Walks backward through dates/cycles on S3, using HEAD requests on idx files
to determine run availability and completeness.
"""

import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

import requests
import streamlit as st

S3_BASE = "https://noaa-gsl-experimental-pds.s3.amazonaws.com"
PREFIX = "HRRRCast"

STANDARD_CYCLES = {"00", "06", "12", "18"}


def is_standard_cycle(cycle: str) -> bool:
    return cycle in STANDARD_CYCLES


def max_fhr_for_cycle(cycle: str) -> int:
    return 48 if is_standard_cycle(cycle) else 18


@st.cache_data(ttl=120)
def list_available_dates() -> list:
    """List date directories in S3. Returns sorted descending (most recent first)."""
    url = f"{S3_BASE}?prefix={PREFIX}/&delimiter=/"
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}

    dates = []
    for cp in root.findall(".//s3:CommonPrefixes/s3:Prefix", ns):
        prefix_text = cp.text
        parts = prefix_text.strip("/").split("/")
        if len(parts) == 2 and parts[1].isdigit() and len(parts[1]) == 8:
            dates.append(parts[1])

    return sorted(set(dates), reverse=True)


@st.cache_data(ttl=120)
def list_available_cycles(date: str) -> list:
    """List cycle hour directories for a given date."""
    url = f"{S3_BASE}?prefix={PREFIX}/{date}/&delimiter=/"
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}

    cycles = []
    for cp in root.findall(".//s3:CommonPrefixes/s3:Prefix", ns):
        prefix_text = cp.text
        parts = prefix_text.strip("/").split("/")
        if len(parts) == 3:
            cycles.append(parts[2])

    return sorted(cycles, reverse=True)


@st.cache_data(ttl=120)
def list_available_members(date: str, cycle: str) -> list:
    """List available member types for a date/cycle.

    Uses S3 listing with max-keys to keep response small,
    then extracts unique member names from filenames.
    """
    url = (
        f"{S3_BASE}?prefix={PREFIX}/{date}/{cycle}/hrrrcast."
        f"&max-keys=500"
    )
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}

    members = set()
    for key_elem in root.findall(".//s3:Contents/s3:Key", ns):
        key = key_elem.text
        fname = key.split("/")[-1]
        # hrrrcast.{member}.t{HH}z.pgrb2.f{FF}[.idx]
        parts = fname.split(".")
        if len(parts) >= 2:
            member_part = parts[1]
            if member_part == "avg" or (
                member_part.startswith("m") and member_part[1:].isdigit()
            ):
                members.add(member_part)

    sorted_members = []
    if "avg" in members:
        sorted_members.append("avg")
        members.discard("avg")
    sorted_members.extend(sorted(members))

    return sorted_members


def _idx_exists(date: str, cycle: str, member: str, fhr: int) -> bool:
    """Check if an idx file exists via HEAD request."""
    from lib.data_fetch import build_idx_url

    url = build_idx_url(date, cycle, member, fhr)
    try:
        resp = requests.head(url, timeout=5)
        return resp.status_code == 200
    except requests.RequestException:
        return False


@st.cache_data(ttl=60)
def get_max_available_fhr(date: str, cycle: str, member: str) -> int:
    """Find the maximum forecast hour available for a run/member.

    Binary search between 0 and the theoretical max.
    """
    theoretical_max = max_fhr_for_cycle(cycle)

    if _idx_exists(date, cycle, member, theoretical_max):
        return theoretical_max

    low, high = 0, theoretical_max
    best = 0
    while low <= high:
        mid = (low + high) // 2
        if _idx_exists(date, cycle, member, mid):
            best = mid
            low = mid + 1
        else:
            high = mid - 1
    return best


@st.cache_data(ttl=120)
def detect_latest_run() -> dict:
    """Find the most recent available HRRRCast run.

    Returns dict with:
      date, cycle, is_complete, max_fhr, warning_message
    """
    try:
        dates = list_available_dates()
    except Exception:
        return {
            "date": None,
            "cycle": None,
            "is_complete": False,
            "max_fhr": 0,
            "warning_message": "Unable to connect to S3 bucket.",
        }

    for date in dates[:5]:
        try:
            cycles = list_available_cycles(date)
        except Exception:
            continue

        for cycle in cycles:
            if not _idx_exists(date, cycle, "avg", 0):
                continue

            theoretical_max = max_fhr_for_cycle(cycle)
            max_avail = get_max_available_fhr(date, cycle, "avg")

            is_complete = max_avail >= theoretical_max
            warning = None
            if not is_complete:
                warning = (
                    f"Run {date}/{cycle}Z appears incomplete — "
                    f"only {max_avail} of {theoretical_max} forecast hours available. "
                    f"Data may still be processing."
                )

            return {
                "date": date,
                "cycle": cycle,
                "is_complete": is_complete,
                "max_fhr": max_avail,
                "warning_message": warning,
            }

    return {
        "date": None,
        "cycle": None,
        "is_complete": False,
        "max_fhr": 0,
        "warning_message": "No HRRRCast runs found in the last 5 days.",
    }
