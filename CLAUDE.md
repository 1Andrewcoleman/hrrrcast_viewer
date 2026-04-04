# CLAUDE.md — HRRRCast Viewer

This file gives Claude Code the context needed to work effectively in this codebase.

---

## What this project is

A Streamlit dashboard for browsing NOAA HRRRCast ensemble weather forecasts. Data lives in a public S3 bucket as GRIB2 files. The app fetches only the needed GRIB2 message via HTTP byte-range requests, renders it to a matplotlib/cartopy map, and animates all forecast hours through a JavaScript player injected into the page via `streamlit.components.v1.html()`.

---

## Tech stack

| Layer | Library |
|-------|---------|
| UI | Streamlit ≥ 1.30 (`components.v1.html` for JS player) |
| Data fetch | `requests` (HTTP Range header against S3) |
| GRIB2 decode | `cfgrib` + `xarray` (via temp `.grib2` file) |
| Map rendering | `matplotlib` + `cartopy` (Agg backend) |
| JPEG encode | `Pillow` (`PIL.Image`) — matplotlib Agg cannot accept `quality` kwarg |
| Colormaps | `matplotlib.colors.LinearSegmentedColormap.from_list()` — always smooth |
| Caching | `@st.cache_data` (per-frame JPEG, ttl=1800), `@st.cache_resource` (colormaps, regions) |

---

## Repository layout

```
app.py                    # Entry point: sidebar, progress bar, components.html injection
config/
  regions.json            # Nested: {"regions": {...}, "cities": {...}}
  variables.json          # Keyed by "GRIB_VAR:level", ~100+ entries
  palettes.json           # Array of 27 palette objects with hex color arrays
lib/
  data_fetch.py           # Byte-range S3 → cfgrib decode → xarray DataArray
  frame_renderer.py       # render_frame_b64(), render_all_frames(), build_status_strings()
  plotting.py             # create_plot() — returns a matplotlib Figure
  colormap_factory.py     # build_colormap(), get_norm_and_cmap()
  region_manager.py       # load_regions(), get_region_groups(), subset_data_to_region()
  run_detection.py        # detect_latest_run(), list_available_*(), get_max_available_fhr()
  variable_catalog.py     # get_variable_config(), get_categories(), get_variables_by_category()
  cache_manager.py        # prefetch_adjacent_fhrs() — currently unused in main flow
```

---

## Critical design constraints

### 1. Animation must never trigger a Streamlit rerun
Streamlit re-executes the entire Python script on every widget interaction. Any frame-advance that touches Python = visible blink. The entire animation loop runs in JavaScript inside a `components.v1.html()` iframe with no communication back to Python. `render_all_frames()` is called **once** per sidebar selection, producing a `list[str | None]` of base64-encoded JPEG strings that are JSON-dumped into the HTML template.

### 2. Never use `ListedColormap` for temperature or continuous-field palettes
`ListedColormap` quantizes colors into discrete steps. At 3 km resolution the result is posterized with large solid-color blocks. **Always use `LinearSegmentedColormap.from_list()`** regardless of palette length. See `lib/colormap_factory.py` — the old `if len >= 20: ListedColormap` branch was removed.

### 3. JPEG encoding must go through Pillow
matplotlib's Agg backend raises `FigureCanvasAgg.print_jpg() got an unexpected keyword argument 'quality'` when `savefig(format='jpeg', quality=N)` is called. The correct pipeline in `frame_renderer.py`:
```python
buf_png = io.BytesIO()
fig.savefig(buf_png, format="png", dpi=dpi)
plt.close(fig)
buf_png.seek(0)
pil_img = Image.open(buf_png).convert("RGB")
buf_jpg = io.BytesIO()
pil_img.save(buf_jpg, format="JPEG", quality=quality, optimize=True)
return base64.b64encode(buf_jpg.read()).decode("ascii")
```
**Never** call `fig.savefig(format='jpeg', quality=...)` directly.

### 4. Use `streamlit.components.v1.html()` for the JS player iframe
`st.iframe()` hardcodes `scrolling=True` in its protobuf, which causes the frontend IFrame component to skip setting an explicit height/overflow on the `<iframe>` element — the element falls back to `height: 100%` and relies on the Streamlit block container resolving correctly. In practice this breaks the player layout (status bar disappears). `st.components.v1.html(html, height=N)` sets `scrolling=False`, which gives predictable fixed-height rendering. Although deprecated in Streamlit 1.56, it still works and is the correct choice for self-contained HTML/JS players that need a fixed pixel height.

### 5. Widget `key=` ownership conflict
If a Streamlit widget is given a `key=` parameter, Streamlit owns that session_state key and will **override** any programmatic `st.session_state[key] = ...` assignment. This was the root cause of the original broken animation (fhr slider refused to update). In the current JS-player architecture there are no animation-related Streamlit widgets at all, so this is no longer a risk — but avoid using `key=` on any widget you also need to update programmatically.

---

## Data pipeline

```
S3 .idx file  →  parse byte offsets  →  HTTP Range request  →  temp .grib2 file
    ↓
cfgrib/xarray decode  →  DataArray (values, latitude, longitude)
    ↓
subset_data_to_region()  →  2D numpy arrays clipped to bounding box
    ↓
create_plot()  →  matplotlib Figure (cartopy map + contourf/pcolormesh)
    ↓
fig.savefig(format='png')  →  PIL.Image.open().save(format='JPEG')  →  base64
    ↓
@st.cache_data(ttl=1800)  stores base64 string  keyed by (date, cycle, member, fhr, var, level, region)
```

---

## S3 URL pattern

```
Base: https://noaa-gsl-experimental-pds.s3.amazonaws.com/HRRRCast

GRIB2: {base}/{YYYYMMDD}/{HH}/hrrrcast.{member}.t{HH}z.pgrb2.f{FF}
Index: {base}/{YYYYMMDD}/{HH}/hrrrcast.{member}.t{HH}z.pgrb2.f{FF}.idx

Member values: "avg", "m00", "m01", ..., "mNN"
Cycle values:  "00", "06", "12", "18"  (standard) or off-cycle two-digit strings
fhr range:     0–48 for standard cycles, 0–18 for off-cycles
```

No AWS credentials needed — the bucket is public (anonymous S3 access).

---

## regions.json structure

The file has a **two-section nested structure** (not a flat dict). Do not flatten it:

```json
{
  "regions": {
    "SE": {"name": "Southeast", "lat_min": 24.5, "lat_max": 37.0,
           "lon_min": -95.0, "lon_max": -75.0, "buffer_deg": 0.5}
  },
  "cities": {
    "Atlanta": {"name": "Atlanta, GA", "lat_min": 31.75, "lat_max": 35.75,
                "lon_min": -86.36, "lon_max": -82.36, "buffer_deg": 0.0}
  }
}
```

`region_manager.load_regions()` merges both sections into a flat dict for lookups.
`region_manager.get_region_groups()` returns the grouped structure for the sidebar selectbox.

---

## variables.json structure

Each key is `"GRIB_VAR:level"` exactly as it appears in the `.idx` file:

```json
"TMP:2 m above ground": {
  "display_name": "2m Temperature",
  "category": "Surface",
  "units": "°F",
  "unit_conversion": {"op": "K_to_F"},
  "palette_id": "temp-nws",
  "vmin": 0, "vmax": 110,
  "mask_below": null, "mask_above": null,
  "contour": false,
  "contour_interval": null
}
```

`unit_conversion.op` values: `K_to_F`, `K_to_C`, `Pa_to_mb`, `m_to_ft`, `m_to_mi`, `ms_to_kt`, `ms_to_mph`, `kg_to_in`, `divide`, `multiply`. See `plotting.apply_unit_conversion()` for implementation.

---

## Key functions and their signatures

```python
# data_fetch.py
fetch_grib_message(date: str, cycle: str, member: str, fhr: int,
                   var: str, level: str) -> dict
# Returns: {"values": np.ndarray, "latitude": np.ndarray, "longitude": np.ndarray, ...}

# plotting.py
create_plot(values, lat, lon, var_config: dict, region_key: str,
            init_str: str, fhr: int, member: str) -> matplotlib.figure.Figure

# frame_renderer.py
render_frame_b64(date, cycle, member, fhr, var, level,
                 region_key, dpi=85, quality=80) -> str | None  # base64 JPEG or None

render_all_frames(date, cycle, member, var_key, region_key, max_fhr,
                  dpi=85, quality=80, progress_callback=None) -> list[str | None]

build_status_strings(date, cycle, member, var_config, region_key, max_fhr) -> list[str]

# region_manager.py
subset_data_to_region(values: np.ndarray, lat: np.ndarray, lon: np.ndarray,
                      region_key: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]

# colormap_factory.py
build_colormap(palette_id: str, n_colors: int = 256) -> matplotlib.colors.Colormap
get_norm_and_cmap(var_config: dict) -> tuple[Normalize | BoundaryNorm | None, Colormap]
```

---

## app.py structure

```
Lines 1–14:    Module docstring
Lines 15–36:   Imports (no components.v1, no datetime, no load_regions)
Lines 38–379:  _build_player_html() — self-contained HTML/CSS/JS player
Lines 382–401: st.set_page_config + CSS injection
Lines 403–490: Sidebar controls (date, cycle, member, region, category, variable)
Lines 491–561: Main area (warning banner, frame rendering loop, components.html injection)
```

`_build_player_html()` **must remain defined before any `st.*` call** that could trigger Python execution. Keep it above `st.set_page_config`.

---

## Caching strategy

| Cache | Decorator | TTL | Key |
|-------|-----------|-----|-----|
| idx file parse | `@st.cache_data(ttl=300)` | 5 min | url |
| GRIB2 message | `@st.cache_data(ttl=600, max_entries=50)` | 10 min | date+cycle+member+fhr+var+level |
| JPEG frame | `@st.cache_data(ttl=1800, max_entries=200)` | 30 min | all of above + region+dpi+quality |
| Region data | `@st.cache_resource` | permanent | — |
| Colormap | `@st.cache_resource` | permanent | palette_id |
| Variable catalog | `@st.cache_resource` | permanent | — |
| Run detection | `@st.cache_data(ttl=120)` | 2 min | — |

---

## Adding a new variable

1. Find the exact `var:level` string in an `.idx` file (use `data_fetch.list_idx_variables()`).
2. Add an entry to `config/variables.json` with the matching key.
3. Choose an appropriate `palette_id` from `config/palettes.json`.
4. Set `unit_conversion.op` to match the needed transform (or `null`).
5. Set `vmin`/`vmax` to reasonable display bounds.
6. No code changes needed — the variable catalog is purely config-driven.

## Adding a new color palette

1. Add an object to the `config/palettes.json` array with a unique `id`, `name`, `type`, and `colors` array of hex strings.
2. Reference the `id` in `variables.json` as `palette_id`.
3. `colormap_factory.build_colormap()` will pick it up automatically.

## Adding a new region or city

Edit `config/regions.json`. Regions go in the `"regions"` section; cities in `"cities"`. Each entry needs `name`, `lat_min`, `lat_max`, `lon_min`, `lon_max`, and `buffer_deg` (use `0.0` for cities, `0.5` for regions). No code changes needed.

---

## Common pitfalls

- **Don't call `plt.close()` before `Image.open(buf_png)`** — the buffer must be read before the figure is closed if the buffer holds the only reference. In the current code, `plt.close(fig)` happens after `fig.savefig()` and before `Image.open()`, which is correct because the PNG data is already in the BytesIO buffer.
- **Don't use `st.rerun()` inside the animation** — this is what caused the original blink. All animation state lives in JavaScript.
- **Don't give animation-related widgets a `key=` parameter** if you also need to update them programmatically — Streamlit will override your value. In the current design there are no such widgets.
- **`var_key` format is `"GRIB_VAR:level"`** — the colon is a separator in app.py: `var, level = sel_var_key.split(":", 1)`. The `split(":", 1)` with maxsplit=1 handles levels that themselves contain colons (none currently, but defensive).
- **Longitude wrapping** — `data_fetch.py` converts 0–360 longitudes to –180–180 after decoding. Downstream code assumes –180–180. Don't remove that step.
