"""
HRRRCast Ensemble Dashboard Viewer

Streamlit dashboard for NOAA HRRRCast ensemble weather forecast data.
Data is fetched via byte-range requests from S3 for near-instant loading.

Animation architecture:
  All forecast-hour frames are pre-rendered to JPEG base64 strings (each
  independently cached by @st.cache_data in lib/frame_renderer.py) and
  passed as a JSON array to a self-contained HTML/JS player injected via
  streamlit.components.v1.html().  JavaScript swaps img.src in-place — one
  element, never removed from the DOM — producing blink-free, GIF-smooth
  animation with zero Streamlit reruns during playback.
"""

import json

import matplotlib
matplotlib.use("Agg")
import streamlit as st
import streamlit.components.v1 as components
from lib.frame_renderer import build_status_strings, render_all_frames
from lib.region_manager import get_region_groups
from lib.run_detection import (
    detect_latest_run,
    get_max_available_fhr,
    list_available_cycles,
    list_available_dates,
    list_available_members,
    max_fhr_for_cycle,
)
from lib.variable_catalog import (
    get_categories,
    get_variable_config,
    get_variables_by_category,
)


# ---------------------------------------------------------------------------
# JS player builder  (defined before first call at runtime)
# ---------------------------------------------------------------------------

def _build_player_html(
    frames_json: str,
    statuses_json: str,
    animation_key: str,
    max_fhr: int,
    player_height: int = 760,
) -> str:
    """Return the full self-contained HTML/JS animation player string.

    The player:
    • Holds all frames in a JS array (data injected by Python as JSON).
    • Swaps img.src in-place on every frame advance — zero DOM replacement,
      zero blink at any playback speed.
    • Manages play/pause, step, slider, and speed entirely in JavaScript —
      no Streamlit reruns during playback.
    • Updates the status bar from a pre-computed STATUSES[] array.
    • Handles null frames (missing data) gracefully.
    • Supports keyboard shortcuts: Space, ←/→, Home, End.
    """
    anim_key_js = json.dumps(animation_key)   # safely JS-quoted

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="dark">
<style>
  *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}

  html, body {{
    height: {player_height}px;
    overflow: hidden;
    background: #0e1117 !important;
    color: #e2e8f0 !important;
    color-scheme: dark;
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    font-size: 13px;
  }}

  #player {{
    display: flex;
    flex-direction: column;
    height: {player_height}px;
    gap: 5px;
    padding: 4px 0 4px 0;
  }}

  /* ---- Status bar ---- */
  #status-bar {{
    flex-shrink: 0;
    background: #1a1f2e !important;
    border: 1px solid #2d3748;
    border-radius: 6px;
    padding: 6px 14px;
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 12px;
    color: #e2e8f0 !important;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}

  /* ---- Image area ---- */
  #img-wrapper {{
    flex: 1 1 auto;
    min-height: 0;
    position: relative;
    background: #1a1f2e;
    border-radius: 4px;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
  }}

  #map-img {{
    display: block;
    max-width: 100%;
    max-height: 100%;
    width: 100%;
    object-fit: contain;
  }}

  #no-data-overlay {{
    display: none;
    position: absolute;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    background: rgba(14, 17, 23, 0.85);
    border: 1px solid #4a5568;
    border-radius: 8px;
    padding: 16px 28px;
    color: #a0aec0;
    font-size: 14px;
    text-align: center;
    pointer-events: none;
    white-space: nowrap;
  }}

  /* ---- Controls ---- */
  #controls {{
    flex-shrink: 0;
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 2px 0;
  }}

  .ctrl-btn {{
    flex-shrink: 0;
    background: #2d3748 !important;
    border: 1px solid #4a5568;
    border-radius: 6px;
    color: #e2e8f0 !important;
    font-size: 15px;
    cursor: pointer;
    padding: 5px 10px;
    min-width: 38px;
    line-height: 1;
    transition: background 0.12s;
    user-select: none;
    -webkit-user-select: none;
  }}
  .ctrl-btn:hover  {{ background: #3d4f6b !important; }}
  .ctrl-btn:active {{ background: #4a617e !important; }}
  .ctrl-btn:disabled {{
    opacity: 0.3;
    cursor: default;
    background: #2d3748 !important;
  }}

  #fhr-label {{
    flex-shrink: 0;
    font-weight: 700;
    font-size: 15px;
    color: #e2e8f0 !important;
    min-width: 50px;
    text-align: center;
    font-family: 'Consolas', 'Courier New', monospace;
    letter-spacing: 0.5px;
  }}

  #fhr-slider {{
    flex: 1 1 auto;
    accent-color: #4299e1;
    cursor: pointer;
    min-width: 0;
  }}

  /* ---- Speed row ---- */
  #speed-row {{
    flex-shrink: 0;
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 0 0 3px 0;
  }}

  #speed-label {{
    flex-shrink: 0;
    color: #718096 !important;
    font-size: 11px;
    white-space: nowrap;
  }}

  #speed-slider {{
    flex: 1 1 auto;
    accent-color: #68d391;
    cursor: pointer;
    min-width: 0;
  }}

  #speed-value {{
    flex-shrink: 0;
    color: #a0aec0 !important;
    font-size: 11px;
    min-width: 38px;
    text-align: right;
  }}

  #kbd-hint {{
    flex-shrink: 0;
    color: #4a5568 !important;
    font-size: 10px;
    white-space: nowrap;
    padding-left: 4px;
  }}
</style>
</head>
<body>
<div id="player" data-anim-key={anim_key_js}>

  <div id="status-bar">Loading\u2026</div>

  <div id="img-wrapper">
    <img id="map-img" src="" alt="Weather map forecast frame" />
    <div id="no-data-overlay">No data available for this forecast hour</div>
  </div>

  <div id="controls">
    <button class="ctrl-btn" id="btn-back" title="Previous frame  (\u2190)">\u23ea</button>
    <button class="ctrl-btn" id="btn-play" title="Play / Pause  (Space)">\u25b6</button>
    <button class="ctrl-btn" id="btn-fwd"  title="Next frame  (\u2192)">\u23e9</button>
    <div id="fhr-label">F000</div>
    <input type="range" id="fhr-slider"
           min="0" max="{max_fhr}" value="0" step="1" />
  </div>

  <div id="speed-row">
    <span id="speed-label">Frame delay:</span>
    <input type="range" id="speed-slider"
           min="100" max="2000" value="600" step="50" />
    <span id="speed-value">0.6 s</span>
    <span id="kbd-hint">Space \u00b7 \u2190 \u2192 \u00b7 Home End</span>
  </div>

</div><!-- #player -->

<script>
(function () {{
  "use strict";

  // \u2500\u2500 Data injected by Python \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  const FRAMES   = {frames_json};
  const STATUSES = {statuses_json};
  const MAX_FHR  = {max_fhr};

  // \u2500\u2500 State \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  let cur      = 0;
  let playing  = false;
  let timerId  = null;
  let frameDelay = 600;   // ms

  // \u2500\u2500 DOM refs \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  const img        = document.getElementById("map-img");
  const overlay    = document.getElementById("no-data-overlay");
  const statusBar  = document.getElementById("status-bar");
  const btnBack    = document.getElementById("btn-back");
  const btnPlay    = document.getElementById("btn-play");
  const btnFwd     = document.getElementById("btn-fwd");
  const fhrLabel   = document.getElementById("fhr-label");
  const fhrSlider  = document.getElementById("fhr-slider");
  const speedSlider = document.getElementById("speed-slider");
  const speedValue  = document.getElementById("speed-value");

  // \u2500\u2500 Core display \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  function showFrame(n) {{
    n = Math.max(0, Math.min(MAX_FHR, n));
    cur = n;

    const b64 = FRAMES[n];
    if (b64 !== null && b64 !== undefined && b64.length > 0) {{
      // Swap src in-place \u2014 the <img> element stays in the DOM, zero blink
      img.src = "data:image/jpeg;base64," + b64;
      overlay.style.display = "none";
    }} else {{
      // Missing frame: keep last valid image, show a non-blocking overlay
      overlay.style.display = "block";
    }}

    statusBar.textContent = STATUSES[n] || "";
    fhrLabel.textContent  = "F" + String(n).padStart(3, "0");
    fhrSlider.value       = n;

    btnBack.disabled = (n === 0);
    btnFwd.disabled  = (n === MAX_FHR);
  }}

  // \u2500\u2500 Play / pause \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  function _scheduleNext() {{
    timerId = setTimeout(function () {{
      showFrame(cur + 1 < FRAMES.length ? cur + 1 : 0);
      if (playing) _scheduleNext();
    }}, frameDelay);
  }}

  function startPlay() {{
    if (playing) return;
    playing = true;
    btnPlay.textContent = "\u23f8";
    _scheduleNext();
  }}

  function stopPlay() {{
    playing = false;
    btnPlay.textContent = "\u25b6";
    clearTimeout(timerId);
    timerId = null;
  }}

  function togglePlay() {{
    playing ? stopPlay() : startPlay();
  }}

  // \u2500\u2500 Button handlers \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  btnBack.addEventListener("click", function () {{
    stopPlay();
    showFrame(cur - 1);
  }});

  btnFwd.addEventListener("click", function () {{
    stopPlay();
    showFrame(cur + 1);
  }});

  btnPlay.addEventListener("click", togglePlay);

  // \u2500\u2500 fhr slider \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  fhrSlider.addEventListener("input", function () {{
    stopPlay();
    showFrame(parseInt(this.value, 10));
  }});

  // \u2500\u2500 Speed slider \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  speedSlider.addEventListener("input", function () {{
    frameDelay = parseInt(this.value, 10);
    speedValue.textContent = (frameDelay / 1000).toFixed(1) + " s";
  }});

  // \u2500\u2500 Keyboard shortcuts \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  document.addEventListener("keydown", function (e) {{
    if (e.target.tagName === "INPUT" && e.target.type === "text") return;
    switch (e.code) {{
      case "Space":      e.preventDefault(); togglePlay(); break;
      case "ArrowLeft":  e.preventDefault(); stopPlay(); showFrame(cur - 1); break;
      case "ArrowRight": e.preventDefault(); stopPlay(); showFrame(cur + 1); break;
      case "Home":       e.preventDefault(); stopPlay(); showFrame(0); break;
      case "End":        e.preventDefault(); stopPlay(); showFrame(MAX_FHR); break;
    }}
  }});

  // \u2500\u2500 Initialize \u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500
  showFrame(0);

}})();
</script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Page config
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="HRRRCast Viewer",
    page_icon=":cloud:",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    /* Tighten up the top padding so the warning banner sits high */
    .block-container { padding-top: 1rem; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Sidebar — all selection controls
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## HRRRCast Viewer")
    st.markdown("---")

    # --- Run detection ---
    with st.spinner("Detecting latest run…"):
        latest = detect_latest_run()

    if latest["date"] is None:
        st.error(latest["warning_message"])
        st.stop()

    # --- Date / Cycle ---
    st.markdown("### Model Run")
    available_dates = list_available_dates()

    default_date_idx = 0
    if latest["date"] in available_dates:
        default_date_idx = available_dates.index(latest["date"])

    sel_date = st.selectbox("Date", available_dates, index=default_date_idx)

    available_cycles = list_available_cycles(sel_date)
    default_cycle_idx = 0
    if sel_date == latest["date"] and latest["cycle"] in available_cycles:
        default_cycle_idx = available_cycles.index(latest["cycle"])

    sel_cycle = st.selectbox("Cycle (UTC)", available_cycles, index=default_cycle_idx)

    # --- Member ---
    st.markdown("### Ensemble Member")
    available_members = list_available_members(sel_date, sel_cycle)

    def format_member(m):
        if m == "avg":
            return "Ensemble Mean"
        return m.upper()

    sel_member = st.selectbox(
        "Member",
        available_members,
        index=0,
        format_func=format_member,
    )

    # --- Region ---
    st.markdown("### Region")
    region_groups = get_region_groups()
    all_region_keys = []
    region_display_map = {}
    for group_label, items in region_groups:
        for key, display_name in items:
            all_region_keys.append(key)
            region_display_map[key] = f"{display_name}  ({group_label})"

    default_region_idx = all_region_keys.index("SE") if "SE" in all_region_keys else 0
    sel_region = st.selectbox(
        "Region",
        all_region_keys,
        index=default_region_idx,
        format_func=lambda k: region_display_map.get(k, k),
    )

    # --- Variable ---
    st.markdown("### Variable")
    categories = get_categories()
    default_cat_idx = categories.index("Surface") if "Surface" in categories else 0
    sel_category = st.selectbox("Category", categories, index=default_cat_idx)

    vars_in_cat = get_variables_by_category(sel_category)
    var_keys = [v["key"] for v in vars_in_cat]
    var_display = {v["key"]: v["display_name"] for v in vars_in_cat}

    sel_var_key = st.selectbox(
        "Variable",
        var_keys,
        format_func=lambda k: var_display.get(k, k),
    )

    st.markdown("---")
    st.caption(
        "Animation controls (▶ ⏸ ⏪ ⏩), speed, and keyboard shortcuts "
        "(Space / ← / →) are in the player below."
    )

# ---------------------------------------------------------------------------
# Main content area
# ---------------------------------------------------------------------------

# --- Warning banner (incomplete / processing run) ---
if (
    latest["warning_message"]
    and sel_date == latest["date"]
    and sel_cycle == latest["cycle"]
):
    st.warning(latest["warning_message"], icon="\u26a0\ufe0f")

# --- Determine max forecast hour ---
max_fhr = get_max_available_fhr(sel_date, sel_cycle, sel_member)
if max_fhr == 0:
    max_fhr = max_fhr_for_cycle(sel_cycle)

# --- Variable config ---
var, level = sel_var_key.split(":", 1)
var_config = get_variable_config(sel_var_key)

# --- Pre-compute status strings for every fhr (fast, always) ---
statuses = build_status_strings(
    sel_date, sel_cycle, sel_member, var_config, sel_region, max_fhr
)

# --- Render all frames with progress bar ---
# On cold cache (~0.3-0.4s × 49 frames ≈ 15-20s): shows a progress bar.
# On warm cache: each render_frame_b64() call is a cache hit (microseconds),
# so the loop finishes before the progress bar is even visible to the user.
_ph = st.empty()
_bar = _ph.progress(0, text="Rendering animation frames…")

def _on_progress(done: int, total: int) -> None:
    _bar.progress(done / total, text=f"Rendering frame {done}/{total}…")

frames = render_all_frames(
    sel_date,
    sel_cycle,
    sel_member,
    sel_var_key,
    sel_region,
    max_fhr,
    dpi=85,
    quality=80,
    progress_callback=_on_progress,
)
_ph.empty()

# --- Calculate iframe height from figure aspect ratio ---
# create_plot() uses 14×8.5 for CONUS, 12×8.5 for all other regions.
# The iframe content fills a ~1000px-wide main area in Streamlit wide layout.
# Add 130px for the status bar + controls chrome.
_fig_w = 14 if sel_region == "CONUS" else 12
_img_h = int(1000 / (_fig_w / 8.5))
_component_height = _img_h + 130

# --- Build JS player and inject ---
frames_json   = json.dumps(frames)     # list[str | None]  — ~5-10 MB
statuses_json = json.dumps(statuses)   # list[str]
animation_key = (
    f"{sel_date}_{sel_cycle}_{sel_member}_{sel_var_key}_{sel_region}"
)

components.html(
    _build_player_html(frames_json, statuses_json, animation_key, max_fhr, _component_height),
    height=_component_height,
)

