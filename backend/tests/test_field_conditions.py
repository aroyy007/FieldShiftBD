"""Soil wetness and NDVI summaries: no invented values, quality-masked, honest labels."""
from datetime import date, timedelta

import pytest

from app.services.earth_observation import field_conditions as fc
from app.services.weather_providers import WeatherProviderError


def _soil_series(base: float, today: date, years=range(2001, 2026), recent_value: float | None = None):
    series = {}
    day = date(2001, 1, 1)
    last = today - timedelta(days=5)
    while day <= last:
        value = base
        if recent_value is not None and (last - day).days < 7 and day.year == last.year:
            value = recent_value
        series[day.strftime("%Y%m%d")] = value
        day += timedelta(days=1)
    return series


def test_soil_position_drier_typical_wetter():
    today = date(2026, 12, 12)
    dry = fc.summarize_soil_wetness(_soil_series(0.5, today, recent_value=0.2), today)
    wet = fc.summarize_soil_wetness(_soil_series(0.5, today, recent_value=0.9), today)
    assert dry["position"] == "drier" and wet["position"] == "wetter"
    assert dry["reference_years"] >= 10 and dry["recent_mean"] == pytest.approx(0.2)


def test_soil_position_none_when_history_too_short():
    series = {(date(2026, 12, 1) + timedelta(days=i)).strftime("%Y%m%d"): 0.4 for i in range(8)}
    out = fc.summarize_soil_wetness(series, date(2026, 12, 12))
    assert out["position"] is None and out["percentile_vs_same_season"] is None


def test_soil_empty_series_raises():
    with pytest.raises(WeatherProviderError):
        fc.summarize_soil_wetness({}, date(2026, 12, 12))


def test_ndvi_drops_cloudy_and_fill_values():
    raw = {"2026-09-14": 8100, "2026-09-30": -3000, "2026-10-16": 7000, "2026-11-01": 9100, "2026-11-17": 6000}
    rel = {"2026-09-14": 0, "2026-09-30": 0, "2026-10-16": 2, "2026-11-01": 1, "2026-11-17": 0}
    out = fc.summarize_ndvi(raw, rel)
    assert [p["date"] for p in out["series"]] == ["2026-09-14", "2026-11-01", "2026-11-17"]
    assert out["dropped_composites"] == 2
    assert out["latest"]["ndvi"] == 0.6 and out["direction"] == "browning"
    assert out["series"][1]["quality"] == "marginal"


def test_ndvi_all_unusable_raises_instead_of_zero():
    with pytest.raises(WeatherProviderError):
        fc.summarize_ndvi({"2026-09-14": 8000}, {"2026-09-14": 3})


def test_envelope_isolates_failures(monkeypatch):
    monkeypatch.setattr(fc, "fetch_soil_wetness", lambda lat, lon: (_ for _ in ()).throw(WeatherProviderError("http_error", "down")))
    monkeypatch.setattr(fc, "fetch_ndvi", lambda lat, lon: {"ok": True})
    out = fc.fetch_field_conditions(24.4, 88.6)
    assert out["soil_wetness"]["state"] == "unavailable" and out["soil_wetness"]["reason"] == "http_error"
    assert out["ndvi"] == {"state": "available", "data": {"ok": True}}


def test_modis_chunks_stay_under_service_limit():
    assert fc._MODIS_CHUNK_DAYS // 16 + 1 <= 10


def test_district_centre_lookup_is_case_insensitive_and_unknown_is_none():
    lat, lon = fc.district_centre("rajshahi")
    assert 24 < lat < 25 and 88 < lon < 89
    assert fc.district_centre("Atlantis") is None and fc.district_centre(None) is None
