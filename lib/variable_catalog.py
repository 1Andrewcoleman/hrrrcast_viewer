"""
Variable catalog — load and query the variables.json config.
"""

import json
import os
import streamlit as st

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config")


@st.cache_resource
def load_variable_catalog() -> dict:
    """Load the full variable catalog from variables.json."""
    path = os.path.join(CONFIG_DIR, "variables.json")
    with open(path) as f:
        return json.load(f)


def get_categories() -> list:
    """Return sorted unique categories."""
    catalog = load_variable_catalog()
    cats = sorted(set(v["category"] for v in catalog.values()))
    return cats


def get_variables_by_category(category: str) -> list:
    """Return list of {key, display_name} for a given category."""
    catalog = load_variable_catalog()
    result = []
    for key, cfg in catalog.items():
        if cfg["category"] == category:
            result.append({"key": key, "display_name": cfg["display_name"]})
    result.sort(key=lambda x: x["display_name"])
    return result


def get_variable_config(var_key: str) -> dict:
    """Look up config for a var:level key. Returns defaults if not found."""
    catalog = load_variable_catalog()
    if var_key in catalog:
        return catalog[var_key]

    return {
        "display_name": var_key,
        "category": "Other",
        "units": "",
        "unit_conversion": None,
        "palette_id": "crameri-batlow",
        "vmin": None,
        "vmax": None,
        "mask_below": None,
        "mask_above": None,
        "contour": False,
        "contour_interval": None,
    }


def get_all_variable_keys() -> list:
    """Return all variable keys sorted by category then display name."""
    catalog = load_variable_catalog()
    items = [(k, v) for k, v in catalog.items()]
    items.sort(key=lambda x: (x[1]["category"], x[1]["display_name"]))
    return [k for k, _ in items]
