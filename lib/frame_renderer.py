"""
Frame renderer — pre-render forecast-hour frames to JPEG base64 strings.

Each frame is independently cached via @st.cache_data so that switching
variables or regions only invalidates frames for the new selection, not
previously rendered sets.  The JS animation player (built in app.py) then
swaps img.src in-place — one element, never removed from the DOM, zero blink.
"""

import base64
import io
import logging
from datetime import datetime, timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import streamlit as st
from PIL import Image

from lib.data_fetch import fetch_grib_message
from lib.plotting import create_plot
from lib.region_manager import load_regions, subset_data_to_region
from lib.variable_catalog import get_variable_config

logger = logging.getLogger(__name__)


@st.cache_data(ttl=1800, max_entries=200, show_spinner=False)
def render_frame_b64(
    date: str,
    cycle: str,
    member: str,
    fhr: int,
    var: str,
    level: str,
    region_key: str,
    dpi: int = 85,
    quality: int = 80,
) -> str | None:
    """Render one forecast-hour frame and return a JPEG base64 string.

    Returns None if data is unavailable (S3 404, variable missing from idx,
    or any other exception).  The JS player treats JSON null as a missing-data
    placeholder and keeps the last valid image visible.

    Args:
        date:       Model run date as YYYYMMDD string.
        cycle:      Model run cycle hour as zero-padded 2-digit string ("06").
        member:     Ensemble member key ("avg", "m00", …).
        fhr:        Forecast hour integer (0-48).
        var:        GRIB variable shortName ("TMP", "REFC", …).
        level:      GRIB level string ("2 m above ground", "surface", …).
        region_key: Key from regions.json ("CONUS", "SE", "Atlanta", …).
        dpi:        Render DPI — 85 balances quality vs payload size.
        quality:    JPEG quality 0-95.  80 is a good default for weather maps.

    Returns:
        Base64-encoded JPEG string (no data-URI prefix), or None on error.
    """
    try:
        # Fetch raw GRIB data (hits @st.cache_data(ttl=600) if already warm)
        data = fetch_grib_message(date, cycle, member, fhr, var, level)

        values_sub, lat_sub, lon_sub = subset_data_to_region(
            data["values"], data["latitude"], data["longitude"], region_key
        )

        var_config = get_variable_config(f"{var}:{level}")

        fig = create_plot(
            values_sub,
            lat_sub,
            lon_sub,
            var_config,
            region_key,
            f"{date}{cycle}",
            fhr,
            member,
        )

        # Override DPI for animation output (smaller than create_plot's 110 DPI).
        # tight_layout() already ran inside create_plot(), so layout fractions are
        # fixed; set_dpi() just changes the pixel dimensions of the saved output.
        fig.set_dpi(dpi)

        # Save as PNG first (matplotlib → PIL) then convert to JPEG with Pillow.
        # This is more reliable than passing format='jpeg' directly to savefig,
        # which is not supported in all matplotlib/backend combinations.
        # Do NOT pass bbox_inches="tight" — create_plot already called
        # tight_layout(pad=1.5); double-applying would change the crop boundary.
        buf_png = io.BytesIO()
        fig.savefig(buf_png, format="png", dpi=dpi, facecolor=fig.get_facecolor())
        plt.close(fig)
        buf_png.seek(0)

        # PNG → JPEG via Pillow (must convert to RGB; PNG may have alpha channel)
        pil_img = Image.open(buf_png).convert("RGB")
        buf_jpg = io.BytesIO()
        pil_img.save(buf_jpg, format="JPEG", quality=quality, optimize=True)
        buf_jpg.seek(0)

        return base64.b64encode(buf_jpg.read()).decode("ascii")

    except Exception as exc:
        logger.warning(
            "render_frame_b64 failed  date=%s cycle=%s member=%s fhr=%s "
            "var=%s level=%s region=%s  error=%s",
            date, cycle, member, fhr, var, level, region_key, exc,
        )
        plt.close("all")   # defensive: avoid figure leak on any exception path
        return None


def render_all_frames(
    date: str,
    cycle: str,
    member: str,
    var_key: str,
    region_key: str,
    max_fhr: int,
    dpi: int = 85,
    quality: int = 80,
    progress_callback=None,
) -> list:
    """Render frames 0..max_fhr, returning a list of b64 strings (or None).

    This function is intentionally NOT cached — it is a thin loop that calls
    the per-frame cached render_frame_b64().  Frame-level caching is preserved
    even when max_fhr grows during a processing run.

    Args:
        date, cycle, member, region_key: Model-run / view parameters.
        var_key:           Combined "VAR:LEVEL" key ("TMP:2 m above ground").
        max_fhr:           Inclusive upper bound; renders fhrs 0..max_fhr.
        dpi:               Passed through to render_frame_b64.
        quality:           JPEG quality, passed through to render_frame_b64.
        progress_callback: Optional callable(completed: int, total: int).
                           Called after each frame — use for st.progress() updates.
                           Exceptions from this callback are silently swallowed.

    Returns:
        List of (max_fhr + 1) items, each str or None.
    """
    var, level = var_key.split(":", 1)
    total = max_fhr + 1
    frames = []

    for i, fhr in enumerate(range(total)):
        frame = render_frame_b64(
            date, cycle, member, fhr, var, level, region_key, dpi, quality
        )
        frames.append(frame)
        if progress_callback is not None:
            try:
                progress_callback(i + 1, total)
            except Exception:
                pass   # never let a UI callback kill the render loop

    return frames


def build_status_strings(
    date: str,
    cycle: str,
    member: str,
    var_config: dict,
    region_key: str,
    max_fhr: int,
) -> list:
    """Pre-compute the status bar string for every forecast hour.

    Returns a list of (max_fhr + 1) human-readable strings that the JS player
    displays in its status bar as frames advance.

    Format:
        "2m Temperature  |  Init: 2026-04-03 06Z  |  F012  |  Valid: 2026-04-03 18Z  |  Southeast  |  Ens Mean"
    """
    init_dt = datetime.strptime(f"{date}{cycle}", "%Y%m%d%H")
    member_label = "Ens Mean" if member == "avg" else member.upper()

    regions = load_regions()
    region_display = regions.get(region_key, {}).get("name", region_key)
    display_name = var_config.get("display_name", "Unknown Variable")

    statuses = []
    for fhr in range(max_fhr + 1):
        valid_dt = init_dt + timedelta(hours=fhr)
        statuses.append(
            f"{display_name}"
            f"  \u00b7  Init\u00a0{init_dt:%Y-%m-%d %H}Z"
            f"  \u00b7  F{fhr:03d}"
            f"  \u00b7  Valid\u00a0{valid_dt:%Y-%m-%d %H}Z"
            f"  \u00b7  {region_display}"
            f"  \u00b7  {member_label}"
        )
    return statuses
