"""
Map plotting — matplotlib + cartopy figure generation for HRRRCast data.

Styled for operational meteorology use: light background, filled land/ocean,
state borders, country borders, lakes, rivers, coastlines.
"""

from datetime import datetime, timedelta

import cartopy.crs as ccrs
import cartopy.feature as cfeature
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
from matplotlib.figure import Figure

from lib.colormap_factory import get_norm_and_cmap
from lib.region_manager import get_region_extent


# ---------------------------------------------------------------------------
# Natural Earth feature colors — standard operational map palette
# ---------------------------------------------------------------------------
LAND_COLOR = "#F6F1EB"
OCEAN_COLOR = "#D6EAF8"
LAKE_COLOR = "#D6EAF8"
STATE_BORDER_COLOR = "#5D6D7E"
COUNTRY_BORDER_COLOR = "#2C3E50"
COAST_COLOR = "#2C3E50"
GRIDLINE_COLOR = "#AAAAAA"


def apply_unit_conversion(values: np.ndarray, conversion: dict | None) -> np.ndarray:
    """Apply unit conversion to data values."""
    if conversion is None:
        return values

    op = conversion.get("op")
    data = values.astype(np.float64)

    if op == "K_to_F":
        return (data - 273.15) * 9.0 / 5.0 + 32.0
    elif op == "K_to_C":
        return data - 273.15
    elif op == "Pa_to_mb":
        return data / 100.0
    elif op == "m_to_ft":
        return data * 3.28084
    elif op == "m_to_mi":
        return data / 1609.344
    elif op == "ms_to_kt":
        return data * 1.94384
    elif op == "ms_to_mph":
        return data * 2.23694
    elif op == "kg_to_in":
        return data / 25.4
    elif op == "divide":
        return data / conversion["value"]
    elif op == "multiply":
        return data * conversion["value"]
    else:
        return data


def apply_masking(values: np.ndarray, var_config: dict) -> np.ndarray:
    """Apply data masking (set masked regions to NaN)."""
    data = values.astype(np.float64)

    mask_below = var_config.get("mask_below")
    mask_above = var_config.get("mask_above")

    if mask_below is not None:
        data[data < mask_below] = np.nan

    if mask_above is not None:
        data[data > mask_above] = np.nan

    return data


def create_plot(
    values: np.ndarray,
    latitude: np.ndarray,
    longitude: np.ndarray,
    var_config: dict,
    region_key: str,
    init_time_str: str,
    fhr: int,
    member: str,
) -> Figure:
    """Create an operational-style map plot.

    Args:
        values: 2D data array (already subsetted to region)
        latitude: 2D latitude array
        longitude: 2D longitude array
        var_config: variable configuration dict
        region_key: region key for extent
        init_time_str: init time as YYYYMMDDHH
        fhr: forecast hour
        member: member name (avg, m00, etc.)

    Returns:
        matplotlib Figure
    """
    # --- Data processing ---
    data = apply_unit_conversion(values, var_config.get("unit_conversion"))
    data = apply_masking(data, var_config)

    norm, cmap = get_norm_and_cmap(var_config)

    if norm is None:
        valid = data[np.isfinite(data)]
        if len(valid) > 0:
            from matplotlib.colors import Normalize
            norm = Normalize(
                vmin=np.nanpercentile(valid, 2),
                vmax=np.nanpercentile(valid, 98),
            )

    cmap = cmap.copy()
    cmap.set_bad(alpha=0)

    lon_min, lon_max, lat_min, lat_max = get_region_extent(region_key)

    # --- Figure setup ---
    is_conus = region_key == "CONUS"
    fig_width = 14 if is_conus else 12
    fig_height = 8.5 if is_conus else 8.5
    fig = Figure(figsize=(fig_width, fig_height), dpi=110, facecolor="white")

    ax = fig.add_subplot(1, 1, 1, projection=ccrs.PlateCarree())

    ax.set_extent([lon_min, lon_max, lat_min, lat_max], crs=ccrs.PlateCarree())

    # --- Base map features (drawn UNDER the data) ---
    res = "50m" if is_conus else "10m"

    ax.add_feature(
        cfeature.NaturalEarthFeature("physical", "ocean", res,
                                     facecolor=OCEAN_COLOR, edgecolor="none"),
        zorder=0,
    )
    ax.add_feature(
        cfeature.NaturalEarthFeature("physical", "land", res,
                                     facecolor=LAND_COLOR, edgecolor="none"),
        zorder=0,
    )
    ax.add_feature(
        cfeature.NaturalEarthFeature("physical", "lakes", res,
                                     facecolor=LAKE_COLOR, edgecolor=COAST_COLOR,
                                     linewidth=0.3),
        zorder=0,
    )

    # --- Plot data ---
    if var_config.get("contour") and var_config.get("contour_interval"):
        interval = var_config["contour_interval"]
        vmin = var_config.get("vmin", np.nanmin(data))
        vmax = var_config.get("vmax", np.nanmax(data))
        levels = np.arange(vmin, vmax + interval, interval)

        cf = ax.contourf(
            longitude, latitude, data,
            levels=levels,
            cmap=cmap,
            transform=ccrs.PlateCarree(),
            extend="both",
            zorder=1,
        )
        ax.contour(
            longitude, latitude, data,
            levels=levels,
            colors="#333333",
            linewidths=0.4,
            transform=ccrs.PlateCarree(),
            zorder=2,
        )
    else:
        cf = ax.pcolormesh(
            longitude, latitude, data,
            cmap=cmap,
            norm=norm,
            transform=ccrs.PlateCarree(),
            shading="auto",
            zorder=1,
        )

    # --- Overlay map features (drawn OVER the data) ---
    ax.add_feature(
        cfeature.NaturalEarthFeature(
            "cultural", "admin_1_states_provinces_lines", res,
            edgecolor=STATE_BORDER_COLOR, facecolor="none", linewidth=0.5,
        ),
        zorder=3,
    )
    ax.add_feature(
        cfeature.NaturalEarthFeature(
            "physical", "coastline", res,
            edgecolor=COAST_COLOR, facecolor="none", linewidth=0.7,
        ),
        zorder=3,
    )
    ax.add_feature(
        cfeature.NaturalEarthFeature(
            "cultural", "admin_0_boundary_lines_land", res,
            edgecolor=COUNTRY_BORDER_COLOR, facecolor="none", linewidth=0.9,
        ),
        zorder=4,
    )

    # --- Gridlines ---
    gl = ax.gridlines(
        draw_labels=True,
        linewidth=0.3,
        color=GRIDLINE_COLOR,
        alpha=0.6,
        linestyle="--",
        zorder=5,
    )
    gl.top_labels = False
    gl.right_labels = False
    gl.xlabel_style = {"size": 8, "color": "#333333"}
    gl.ylabel_style = {"size": 8, "color": "#333333"}

    # --- Colorbar ---
    cbar = fig.colorbar(
        cf, ax=ax, orientation="vertical", pad=0.02, shrink=0.82, aspect=30,
    )
    units = var_config.get("units", "")
    cbar.set_label(units, fontsize=11, color="#1f2937", fontweight="bold")
    cbar.ax.tick_params(labelsize=9, colors="#1f2937")

    # --- Title ---
    init_dt = datetime.strptime(init_time_str, "%Y%m%d%H")
    valid_dt = init_dt + timedelta(hours=fhr)

    member_label = "Ens Mean" if member == "avg" else member.upper()
    from lib.region_manager import load_regions
    region_name = load_regions().get(region_key, {}).get("name", region_key)

    title = (
        f"{var_config.get('display_name', '')}  |  "
        f"Init: {init_dt:%Y-%m-%d %H}Z  |  "
        f"F{fhr:03d}  |  "
        f"Valid: {valid_dt:%Y-%m-%d %H}Z\n"
        f"{region_name}  |  {member_label}"
    )
    ax.set_title(title, fontsize=13, fontweight="bold", color="#1a1a1a", pad=12)

    fig.tight_layout(pad=1.5)
    return fig
