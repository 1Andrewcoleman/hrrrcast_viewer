# HRRRCast Ensemble Viewer

A Streamlit dashboard for browsing and animating [NOAA HRRRCast](https://gsl.noaa.gov/topics/machine-learning/hrrrcast) ensemble weather forecast data at 3-km resolution across the CONUS.

---

## Features

- **Blink-free animation** — all forecast-hour frames are pre-rendered to JPEG and handed off to a self-contained JavaScript player inside an `st.iframe`. Playback runs entirely in JS with zero Streamlit reruns, producing smooth GIF-like animation.
- **Byte-range S3 fetching** — only the specific GRIB2 message needed (~1.5–3 MB) is downloaded per request via HTTP `Range` headers, rather than the full 300–500 MB model file.
- **Operational-style maps** — matplotlib + cartopy with `cfeatures` (states, coasts, countries, ocean fill, lakes). Smooth continuous color gradients at 3-km resolution.
- **Ensemble member selection** — ensemble mean (`avg`) or any individual member (`m00`–`mNN`).
- **Broad regions + city zoom** — 10 predefined CONUS regions and 62 major cities, each with a ±2° bounding box.
- **Rich variable catalog** — 100+ variables across Surface, Upper Air, Winds, Moisture, Cloud, Convective, Dynamics, Winter, and Radar categories.
- **Run detection** — auto-detects the latest available HRRRCast model run and warns when a run is still in progress.
- **Per-frame caching** — `@st.cache_data(ttl=1800, max_entries=200)` means cold rendering (~15–20 s for 49 frames) only happens once; subsequent visits are instant cache hits.

---

## Data Source

Data is served from the **NOAA GSL Experimental Public Dataset S3 bucket**:

```
https://noaa-gsl-experimental-pds.s3.amazonaws.com/HRRRCast/{YYYYMMDD}/{HH}/hrrrcast.{member}.t{HH}z.pgrb2.f{FF}
```

Companion `.idx` index files are used to locate byte offsets for individual GRIB2 messages. No AWS credentials are required — the bucket is public.

**Standard cycles** (`00Z`, `06Z`, `12Z`, `18Z`) run out to **F048**. Off-cycle runs go to **F018**.

---

## Requirements

- Python 3.9+
- Dependencies listed in `requirements.txt`:

```
streamlit>=1.30
xarray
cfgrib
eccodes
matplotlib
cartopy
geopandas
requests
numpy
pillow
pyproj
```

> **Note:** `eccodes` and `cartopy` can be tricky to install via pip alone. Using `conda` is recommended:
> ```bash
> conda install -c conda-forge eccodes cartopy
> ```

---

## Installation

```bash
# 1. Clone the repository
git clone https://github.com/1Andrewcoleman/hrrrcast_viewer.git
cd hrrrcast_viewer

# 2. Create and activate a virtual environment (recommended)
python -m venv .venv
source .venv/bin/activate        # macOS/Linux
# .venv\Scripts\activate         # Windows

# 3. Install dependencies
pip install -r requirements.txt

# 4. If cartopy/eccodes fail via pip, use conda instead:
# conda env create -f environment.yml  (or install manually)
```

---

## Running the App

```bash
streamlit run app.py
```

The app opens at `http://localhost:8501` by default.

---

## Usage

### Sidebar Controls

| Control | Description |
|---------|-------------|
| **Date** | Select model run date (most recent first) |
| **Cycle (UTC)** | Select initialization cycle: `00`, `06`, `12`, `18`, or off-cycles |
| **Member** | `Ensemble Mean` or a specific member (`M00`–`MNN`) |
| **Region** | Broad CONUS region or a city zoom (grouped in the dropdown) |
| **Category** | Variable category (Surface, Upper Air, Winds, etc.) |
| **Variable** | Specific variable within the selected category |

After making a selection, the app renders all forecast-hour frames in the background (with a progress bar on first load) and launches the JS player.

### Animation Player

| Control | Action |
|---------|--------|
| **⏪** | Step back one forecast hour |
| **▶ / ⏸** | Play / Pause |
| **⏩** | Step forward one forecast hour |
| **fhr slider** | Jump directly to any forecast hour |
| **Frame delay slider** | Adjust playback speed (100 ms – 2000 ms per frame) |
| `Space` | Play / Pause |
| `←` / `→` | Step back / forward |
| `Home` / `End` | Jump to F000 / last frame |

---

## Project Structure

```
hrrrcast_viewer/
├── app.py                    # Streamlit entry point + JS player builder
├── requirements.txt
├── config/
│   ├── regions.json          # CONUS regions + 62 city bounding boxes
│   ├── variables.json        # Variable catalog (100+ entries)
│   └── palettes.json         # 27 geoscience color palettes
└── lib/
    ├── __init__.py
    ├── data_fetch.py         # Byte-range S3 GRIB2 fetching & decoding
    ├── frame_renderer.py     # Per-frame JPEG rendering + caching
    ├── plotting.py           # matplotlib/cartopy map generation
    ├── colormap_factory.py   # Smooth LinearSegmentedColormap builder
    ├── region_manager.py     # Region/city lookup + data subsetting
    ├── run_detection.py      # S3 run discovery + completeness check
    ├── variable_catalog.py   # Variable config lookup helpers
    └── cache_manager.py      # Adjacent-fhr prefetch helpers
```

---

## Variables Catalog

Variables are grouped into categories:

| Category | Examples |
|----------|---------|
| **Surface** | 2m Temperature, 2m Dewpoint, MSLP, Surface Wind Gust, Visibility, Precipitation |
| **Winds** | 10m Wind Speed/Direction, 80m Wind, Surface Wind Gust |
| **Moisture** | 2m Relative Humidity, Precipitable Water |
| **Convective** | CAPE, CIN |
| **Cloud** | Total/Low/Mid/High Cloud Cover, Cloud Ceiling Height |
| **Radar** | Composite Reflectivity (dBZ) |
| **Dynamics** | 0-1 km / 0-3 km Helicity, Relative Vorticity, Wind Shear |
| **Winter** | Freezing Rain, Freezing Level Height |
| **Upper Air** | Heights, Temps, Wind, RH at 200–1000 mb |

---

## Regions & Cities

**10 broad CONUS regions:** CONUS, Southeast, Northeast, Northwest, Southwest, North, South, East, West, Midwest.

**62 major cities** including: New York, Los Angeles, Chicago, Houston, Atlanta, Miami, Seattle, Denver, Dallas, Phoenix, and many more — each zoomed to a ~4°×4° area.

---

## Architecture Notes

### Why pre-render all frames?
Streamlit's execution model re-runs the entire Python script on every widget interaction. If each animation step triggered a rerun, every frame advance would cause a full Python execution cycle plus a DOM replacement — producing visible blink. By pre-rendering all frames to base64 JPEG strings and passing them to JavaScript, all animation logic runs entirely in the browser with zero Python involvement.

### Why JPEG via Pillow?
matplotlib's Agg backend does not accept a `quality` keyword argument for JPEG output. PNG is saved first (`fig.savefig(format='png')`), then converted to JPEG at the desired quality using `PIL.Image`. This avoids the `FigureCanvasAgg.print_jpg() got an unexpected keyword argument 'quality'` error.

### Why `st.iframe` instead of `st.components.v1.html`?
`st.components.v1.html` was deprecated in Streamlit 1.56 in favor of `st.iframe`, which accepts raw HTML strings directly (auto-detected) alongside URLs and local file paths.

---

## License

This project is provided for research and educational use. HRRRCast data is provided by NOAA GSL under a public domain license.
