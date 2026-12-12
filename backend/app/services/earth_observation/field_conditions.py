"""Soil wetness and vegetation greenness for one farm location (Module 4).

Two keyless NASA sources, each tolerant of failure on its own:

* **Soil wetness** — NASA POWER daily ``GWETTOP`` (surface) and ``GWETROOT``
  (root zone), a 0–1 wetness fraction from NASA's GEOS land model on a coarse
  grid. It is *modelled* area-level wetness, not a SMAP retrieval and not a
  field probe reading. The latest week is placed against the same time of year
  in 2001 onward so a farmer sees "drier / typical / wetter than usual".
* **Vegetation greenness (NDVI)** — MODIS Terra MOD13Q1, a 16-day, 250 m
  composite read for the pixel at the farm point through the ORNL DAAC MODIS
  web service. Cloudy or low-quality composites are dropped with the product's
  own pixel-reliability band; they are never filled in.

Pure fetch-and-normalise functions: no database, no farm state. Numbers that
cannot be computed are ``None`` with a reason, never zero.
"""

from __future__ import annotations

import json
import math
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Any

from app.services.weather_providers import (
    WeatherProviderError,
    _http_json,
    _is_finite_reading,
    _validate_coords,
)

_POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
_MODIS_URL = "https://modis.ornl.gov/rst/api/v1/MOD13Q1/subset"
_POWER_LAG_DAYS = 5
_SOIL_RECENT_DAYS = 7
_SOIL_SERIES_DAYS = 45
_SOIL_WINDOW_HALF_DAYS = 10
_MIN_REFERENCE_YEARS = 10
_FIRST_REFERENCE_YEAR = 2001
# The MODIS service refuses more than 10 composites per request; 144 days spans
# at most 9 sixteen-day composites.
_MODIS_CHUNK_DAYS = 144
_MODIS_CHUNKS = 2
_NDVI_SCALE = 0.0001
_NDVI_VALID_RANGE = (-2000, 10000)
_NDVI_GOOD_RELIABILITY = (0, 1)  # 0 good data, 1 marginal data
# The MODIS and long POWER requests are slow (4–11 s is normal), so they get a
# longer timeout and one retry on a network failure.
_SLOW_TIMEOUT_SECONDS = 40.0
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fc")
# Separate pool for the two top-level jobs so they can never wait on their own workers.
_OUTER_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fc-top")

SOIL_LABELS = {
    "drier": ("Drier than usual for this time of year", "বছরের এই সময়ের তুলনায় শুকনো"),
    "typical": ("About usual for this time of year", "বছরের এই সময়ের মতোই"),
    "wetter": ("Wetter than usual for this time of year", "বছরের এই সময়ের তুলনায় ভেজা"),
}


def _get_json(url: str):
    try:
        return _http_json(url, timeout=_SLOW_TIMEOUT_SECONDS)
    except WeatherProviderError as exc:
        if exc.code not in {"network_error", "timeout"}:
            raise
        return _http_json(url, timeout=_SLOW_TIMEOUT_SECONDS)


def _round(value: float | None, digits: int = 3) -> float | None:
    return None if value is None else round(value, digits)


# ── Location fallback ─────────────────────────────────────────────────────────
_CENTRES_PATH = Path(__file__).resolve().parents[2] / "data" / "bd_district_centres.json"


@lru_cache(maxsize=1)
def _district_centres() -> dict[str, dict[str, float]]:
    return json.loads(_CENTRES_PATH.read_text(encoding="utf-8"))["districts"]


def district_centre(name: str | None) -> tuple[float, float] | None:
    """Label point of a Bangladesh district, for farms saved without a GPS pin."""
    if not name:
        return None
    wanted = name.strip().casefold()
    for district, point in _district_centres().items():
        if district.casefold() == wanted:
            return point["latitude"], point["longitude"]
    return None


# ── Soil wetness ──────────────────────────────────────────────────────────────
@lru_cache(maxsize=64)
def _fetch_power_soil(latitude: float, longitude: float, as_of_day: str) -> dict[str, dict[str, float]]:
    """Daily GWETTOP / GWETROOT from 2001 to ``as_of_day`` minus the POWER lag."""
    as_of = date.fromisoformat(as_of_day)
    end_day = as_of - timedelta(days=_POWER_LAG_DAYS)
    query = urllib.parse.urlencode({
        "parameters": "GWETTOP,GWETROOT",
        "community": "AG",
        "latitude": latitude,
        "longitude": longitude,
        "start": f"{_FIRST_REFERENCE_YEAR}0101",
        "end": end_day.strftime("%Y%m%d"),
        "format": "JSON",
    })
    data = _get_json(f"{_POWER_URL}?{query}")
    params = (((data or {}).get("properties") or {}).get("parameter")) or {}
    out: dict[str, dict[str, float]] = {}
    for name in ("GWETTOP", "GWETROOT"):
        out[name] = {
            day: float(value)
            for day, value in (params.get(name) or {}).items()
            if _is_finite_reading(value) and 0.0 <= float(value) <= 1.0
        }
    return out


def _same_season_values(series: dict[str, float], anchor: date, year: int) -> list[float]:
    try:
        center = anchor.replace(year=year)
    except ValueError:  # 29 February is not shifted into another year
        center = anchor.replace(year=year, day=28)
    values = []
    for offset in range(-_SOIL_WINDOW_HALF_DAYS, _SOIL_WINDOW_HALF_DAYS + 1):
        day = (center + timedelta(days=offset)).strftime("%Y%m%d")
        if day in series:
            values.append(series[day])
    return values


def summarize_soil_wetness(series: dict[str, float], today: date) -> dict[str, Any]:
    """Latest-week wetness plus a comparison with the same season in earlier years."""
    days = sorted(series)
    if not days:
        raise WeatherProviderError("soil_no_data", "no valid soil wetness observations")
    last = datetime.strptime(days[-1], "%Y%m%d").date()
    recent_days = [d for d in days if (last - datetime.strptime(d, "%Y%m%d").date()).days < _SOIL_RECENT_DAYS]
    recent = mean(series[d] for d in recent_days)

    yearly_means = []
    for year in range(_FIRST_REFERENCE_YEAR, last.year):
        values = _same_season_values(series, last, year)
        if len(values) >= _SOIL_WINDOW_HALF_DAYS:  # at least half the window observed
            yearly_means.append(mean(values))

    position = None
    percentile = None
    if len(yearly_means) >= _MIN_REFERENCE_YEARS:
        below = sum(1 for value in yearly_means if value < recent)
        equal = sum(1 for value in yearly_means if value == recent)
        percentile = round(100.0 * (below + 0.5 * equal) / len(yearly_means))
        position = "drier" if percentile < 20 else "wetter" if percentile > 80 else "typical"

    cutoff = last - timedelta(days=_SOIL_SERIES_DAYS - 1)
    trend = [{"date": datetime.strptime(d, "%Y%m%d").date().isoformat(), "wetness": round(series[d], 3)}
             for d in days if datetime.strptime(d, "%Y%m%d").date() >= cutoff]
    return {
        "latest_date": last.isoformat(),
        "recent_mean": round(recent, 3),
        "position": position,
        "percentile_vs_same_season": percentile,
        "reference_years": len(yearly_means),
        "reference_median": _round(sorted(yearly_means)[len(yearly_means) // 2]) if yearly_means else None,
        "trend": trend,
    }


def fetch_soil_wetness(lat: float, lon: float, as_of: date | None = None) -> dict[str, Any]:
    _validate_coords(lat, lon)
    as_of_day = (as_of or date.today()).isoformat()
    raw = _fetch_power_soil(round(lat, 1), round(lon, 1), as_of_day)
    root = summarize_soil_wetness(raw["GWETROOT"], as_of or date.today()) if raw["GWETROOT"] else None
    top = summarize_soil_wetness(raw["GWETTOP"], as_of or date.today()) if raw["GWETTOP"] else None
    if root is None and top is None:
        raise WeatherProviderError("soil_no_data", "no valid soil wetness observations")
    return {
        "provider": "nasa-power",
        "product": "GWETROOT / GWETTOP (GEOS land-model soil wetness)",
        "scale_note_en": ("Modelled wetness fraction (0 = dry, 1 = saturated) on a grid about 55 × 64 km wide. "
                          "It describes the area, not your plot, and is not a SMAP retrieval or a probe reading."),
        "scale_note_bn": ("মডেল-ভিত্তিক ভেজা ভাব (০ = শুকনো, ১ = পুরো ভেজা), প্রায় ৫৫ × ৬৪ কিমি এলাকার তথ্য। "
                          "এটি আপনার জমির নয়, এলাকার চিত্র; SMAP বা মাঠের যন্ত্রের মাপ নয়।"),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "root_zone": root,
        "surface": top,
    }


# ── NDVI ──────────────────────────────────────────────────────────────────────
def _modis_date(day: date) -> str:
    return f"A{day.year}{day.timetuple().tm_yday:03d}"


def _modis_band(lat: float, lon: float, band: str, start: date, end: date) -> dict[str, int]:
    query = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "band": band,
        "startDate": _modis_date(start), "endDate": _modis_date(end),
        "kmAboveBelow": 0, "kmLeftRight": 0,
    })
    data = _get_json(f"{_MODIS_URL}?{query}")
    if not isinstance(data, dict):
        raise WeatherProviderError("modis_bad_payload", f"MODIS service said: {str(data)[:120]}")
    out: dict[str, int] = {}
    for row in data.get("subset") or []:
        values = row.get("data") or []
        if values and isinstance(values[0], (int, float)) and math.isfinite(values[0]):
            out[row["calendar_date"]] = int(values[0])
    return out


@lru_cache(maxsize=64)
def _fetch_modis(lat: float, lon: float, as_of_day: str) -> tuple[dict[str, int], dict[str, int]]:
    as_of = date.fromisoformat(as_of_day)
    windows = []
    end = as_of
    for _ in range(_MODIS_CHUNKS):
        start = end - timedelta(days=_MODIS_CHUNK_DAYS)
        windows.append((start, end))
        end = start - timedelta(days=1)
    jobs = [(band, window) for window in windows
            for band in ("250m_16_days_NDVI", "250m_16_days_pixel_reliability")]
    futures = [_POOL.submit(_modis_band, lat, lon, band, window[0], window[1]) for band, window in jobs]
    ndvi: dict[str, int] = {}
    reliability: dict[str, int] = {}
    for (band, _), future in zip(jobs, futures):
        (ndvi if band.endswith("NDVI") else reliability).update(future.result())
    return ndvi, reliability


def summarize_ndvi(ndvi_raw: dict[str, int], reliability: dict[str, int]) -> dict[str, Any]:
    """Keep good composites only and describe the recent greenness trend."""
    points, dropped = [], 0
    for day in sorted(ndvi_raw):
        raw = ndvi_raw[day]
        usable = (_NDVI_VALID_RANGE[0] <= raw <= _NDVI_VALID_RANGE[1]
                  and reliability.get(day) in _NDVI_GOOD_RELIABILITY)
        if usable:
            points.append({"date": day, "ndvi": round(raw * _NDVI_SCALE, 3),
                           "quality": "good" if reliability.get(day) == 0 else "marginal"})
        else:
            dropped += 1
    if not points:
        raise WeatherProviderError("ndvi_no_data", "no usable MODIS composites in the period")
    latest = points[-1]
    previous = points[-2]["ndvi"] if len(points) >= 2 else None
    change = None if previous is None else round(latest["ndvi"] - previous, 3)
    if change is None:
        direction = None
    elif change > 0.05:
        direction = "greening"
    elif change < -0.05:
        direction = "browning"
    else:
        direction = "steady"
    peak = max(points, key=lambda p: p["ndvi"])
    return {
        "latest": latest,
        "previous_ndvi": previous,
        "change_since_previous": change,
        "direction": direction,
        "peak": peak,
        "usable_composites": len(points),
        "dropped_composites": dropped,
        "series": points,
    }


def fetch_ndvi(lat: float, lon: float, as_of: date | None = None) -> dict[str, Any]:
    _validate_coords(lat, lon)
    day = (as_of or date.today()).isoformat()
    ndvi_raw, reliability = _fetch_modis(round(lat, 4), round(lon, 4), day)
    summary = summarize_ndvi(ndvi_raw, reliability)
    return {
        "provider": "nasa-modis",
        "product": "MOD13Q1.061 NDVI, 16-day composite, 250 m",
        "scale_note_en": ("Greenness of the 250 m satellite pixel at your saved location, from 16-day composites. "
                          "Cloudy or low-quality composites are left out. NDVI shows how green the ground looks; it does "
                          "not identify the crop, disease or yield, and the pixel may include roads, water or neighbouring fields."),
        "scale_note_bn": ("আপনার সংরক্ষিত অবস্থানের ২৫০ মিটার স্যাটেলাইট পিক্সেলের সবুজের মাত্রা (১৬ দিনের সমন্বিত ছবি)। "
                          "মেঘলা বা কম মানের ছবি বাদ দেওয়া হয়েছে। NDVI শুধু জমি কতটা সবুজ দেখায় তা বলে; ফসল, রোগ বা ফলন চেনায় না, "
                          "আর পিক্সেলে রাস্তা, পানি বা পাশের জমিও থাকতে পারে।"),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        **summary,
    }


# ── Combined envelope ─────────────────────────────────────────────────────────
def _settle(future) -> dict[str, Any]:
    try:
        return {"state": "available", "data": future.result()}
    except WeatherProviderError as exc:
        return {"state": "unavailable", "reason": exc.code, "detail": str(exc)}
    except Exception as exc:  # one provider must never fail the whole call
        return {"state": "unavailable", "reason": "unexpected_error", "detail": str(exc)}


def fetch_field_conditions(lat: float, lon: float) -> dict[str, Any]:
    _validate_coords(lat, lon)
    soil = _OUTER_POOL.submit(fetch_soil_wetness, lat, lon)
    ndvi = _OUTER_POOL.submit(fetch_ndvi, lat, lon)
    return {
        "coordinates": {"latitude": lat, "longitude": lon},
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "soil_wetness": _settle(soil),
        "ndvi": _settle(ndvi),
    }
