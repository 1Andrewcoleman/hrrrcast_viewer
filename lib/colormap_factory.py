"""
Colormap factory — build matplotlib colormaps from palettes.json.

All palettes with ≥3 anchor colors are interpolated into smooth
LinearSegmentedColormaps.  This gives temperature fields (and everything
else) the continuous gradient needed to show 3-km detail.

Discrete / stepped color bins are achieved via contour mode in the
variable config, NOT via the colormap itself.
"""

import json
import os

import matplotlib.colors as mcolors
import numpy as np
import streamlit as st

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config")


@st.cache_resource
def load_palettes() -> dict:
    """Load palettes from palettes.json, keyed by id."""
    path = os.path.join(CONFIG_DIR, "palettes.json")
    with open(path) as f:
        palette_list = json.load(f)
    return {p["id"]: p for p in palette_list}


@st.cache_resource
def build_colormap(palette_id: str, n_colors: int = 256) -> mcolors.Colormap:
    """Build a smooth matplotlib colormap from a palette entry.

    Always uses LinearSegmentedColormap so that data is shown as a
    continuous gradient — no stepped / blocky colour bands.
    """
    palettes = load_palettes()

    if palette_id not in palettes:
        import matplotlib.pyplot as plt
        return plt.cm.viridis

    palette = palettes[palette_id]
    hex_colors = palette["colors"]

    if len(hex_colors) <= 2:
        return mcolors.ListedColormap(hex_colors)

    # Always interpolate — produces smooth gradients at 3-km resolution
    rgb_colors = [mcolors.hex2color(h) for h in hex_colors]
    cmap = mcolors.LinearSegmentedColormap.from_list(
        palette_id, rgb_colors, N=n_colors,
    )

    return cmap


def get_norm_and_cmap(var_config: dict) -> tuple:
    """Return (Normalize, colormap) for a variable.

    For contour variables with discrete levels, uses BoundaryNorm.
    For continuous variables, uses standard Normalize.
    """
    cmap = build_colormap(var_config["palette_id"])

    vmin = var_config.get("vmin")
    vmax = var_config.get("vmax")

    if var_config.get("contour") and var_config.get("contour_interval"):
        interval = var_config["contour_interval"]
        if vmin is not None and vmax is not None:
            levels = np.arange(vmin, vmax + interval, interval)
            norm = mcolors.BoundaryNorm(levels, cmap.N)
            return norm, cmap

    if vmin is not None and vmax is not None:
        norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
    else:
        norm = None

    return norm, cmap
