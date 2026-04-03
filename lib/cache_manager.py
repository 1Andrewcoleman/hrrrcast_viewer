"""
Cache manager — background pre-fetching for smooth animation.
"""

import threading
from concurrent.futures import ThreadPoolExecutor


def prefetch_adjacent_fhrs(
    date: str,
    cycle: str,
    member: str,
    current_fhr: int,
    var: str,
    level: str,
    max_fhr: int,
):
    """Pre-fetch data for fhr-1 and fhr+1 in background threads.

    Calls fetch_grib_message which populates st.cache_data.
    """
    from lib.data_fetch import fetch_grib_message

    targets = []
    if current_fhr + 1 <= max_fhr:
        targets.append(current_fhr + 1)
    if current_fhr + 2 <= max_fhr:
        targets.append(current_fhr + 2)

    def _fetch(fhr):
        try:
            fetch_grib_message(date, cycle, member, fhr, var, level)
        except Exception:
            pass

    for target_fhr in targets:
        t = threading.Thread(target=_fetch, args=(target_fhr,), daemon=True)
        t.start()


def warm_cache_for_animation(
    date: str,
    cycle: str,
    member: str,
    var: str,
    level: str,
    fhr_start: int,
    fhr_end: int,
):
    """Pre-fetch a range of forecast hours for smooth animation.

    Uses ThreadPoolExecutor with limited workers to avoid overwhelming S3.
    """
    from lib.data_fetch import fetch_grib_message

    def _fetch(fhr):
        try:
            fetch_grib_message(date, cycle, member, fhr, var, level)
        except Exception:
            pass

    fhrs = list(range(fhr_start, min(fhr_end + 1, fhr_start + 10)))

    with ThreadPoolExecutor(max_workers=3) as executor:
        executor.map(_fetch, fhrs)
