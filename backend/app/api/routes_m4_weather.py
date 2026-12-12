"""Module 4 (Weather Intelligence & Alerts) HTTP routes.

All paths live under ``/weather`` (per-module router convention,
``backend/guide.md``). The endpoints wire together the M4 service layer:

* provider adapters      (:mod:`app.services.weather_providers`)
* authenticated M3 farm-state projection (:mod:`app.services.farm_state_read_slice`)
* suppression engine     (:mod:`app.services.weather_suppression`)

Core product rule enforced here: an *assessment* returns farmer-facing ALERTS,
not a weather report. The raw forecast is only exposed on an explicitly-named
debug endpoint, never as the primary farmer output.

This router is deliberately read-only for now (no DB writes). Persisting
emitted alerts to ``weather_alerts`` is a follow-up once a live Postgres +
migration are in place; the result objects already carry everything needed.
"""

from __future__ import annotations

import dataclasses
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Annotated

from app.core.auth import get_current_farmer_id
from app.core.database import get_db
from app.services.farm_state_read_slice import get_owned_farm_state_slice

from app.schemas.weather import (
    ProviderStatusOut,
    SuppressedEventOut,
    WeatherAlertOut,
    WeatherAssessmentOut,
)
from app.services import mock_farm_state
from sqlalchemy import select

from app.models.core import Farmland
from app.services.earth_observation.field_conditions import district_centre, fetch_field_conditions
from app.services.weather_providers import WeatherProviderError, fetch_weather
from app.services.weather_suppression import SuppressionResult, run_suppression

router = APIRouter(prefix="/weather", tags=["Weather (M4)"])
DbSession = Annotated[Session, Depends(get_db)]
CurrentFarmerId = Annotated[uuid.UUID, Depends(get_current_farmer_id)]


def _get_weather_farm(
    db: Session, farmland_id: uuid.UUID, farmer_id: uuid.UUID
) -> mock_farm_state.FarmStateSlice:
    farm = get_owned_farm_state_slice(db, farmland_id, farmer_id)
    if farm is None:
        raise HTTPException(status_code=404, detail="Farmland not found")
    if farm.latitude is None or farm.longitude is None:
        # No saved pin: fall back to the district's label point so the farmer
        # still gets weather. Rain and heat events are regional, so this is a
        # reasonable basis; saving the farm location makes it exact.
        farmland = db.scalar(select(Farmland).where(Farmland.id == farmland_id))
        centre = district_centre(farmland.district if farmland else None)
        if centre is None:
            raise HTTPException(
                status_code=422,
                detail="Farmland coordinates are required for a weather assessment.",
            )
        farm = dataclasses.replace(farm, latitude=centre[0], longitude=centre[1])
    return farm


def _provider_statuses(weather: dict[str, Any]) -> list[ProviderStatusOut]:
    statuses: list[ProviderStatusOut] = []
    for provider, block in (("open-meteo", weather.get("forecast")),
                            ("nasa-power", weather.get("nasa_power"))):
        block = block or {}
        statuses.append(
            ProviderStatusOut(
                provider=provider,
                state=block.get("state", "unavailable"),
                reason=block.get("reason"),
            )
        )
    return statuses


def _build_assessment(
    farm: mock_farm_state.FarmStateSlice,
    weather: dict[str, Any],
    result: SuppressionResult,
) -> WeatherAssessmentOut:
    alerts = [
        WeatherAlertOut(
            title=d.title,
            message=d.message,
            recommended_action=d.recommended_action,
            severity=d.event.severity,
            event_type=d.event.event_type,
            triggering_task_titles=[t.title for t in d.triggering_tasks],
        )
        for d in result.alerts
    ]
    suppressed = [
        SuppressedEventOut(
            event_type=d.event.event_type,
            severity=d.event.severity,
            suppression_reason=d.suppression_reason or "",
        )
        for d in result.suppressed
    ]
    coords = weather.get("coordinates") or {
        "latitude": farm.latitude,
        "longitude": farm.longitude,
    }
    return WeatherAssessmentOut(
        farmland_id=str(farm.farmland_id),
        crop_name=farm.crop_name,
        growth_stage=farm.growth_stage,
        location_name=farm.location_name,
        coordinates=coords,
        assessed_at=date.today(),
        providers=_provider_statuses(weather),
        alerts=alerts,
        suppressed_events=suppressed,
        detected_event_count=len(result.detected_events),
    )


@router.get("/assessment/{farmland_id}", response_model=WeatherAssessmentOut)
def get_weather_assessment(
    farmland_id: uuid.UUID, db: DbSession, farmer_id: CurrentFarmerId
) -> WeatherAssessmentOut:
    """Assess weather for a farmland and return ALERTS (never a bare report).

    Fetches both providers for the authenticated farmland's location, runs the
    suppression engine against live M3 crop/stage/task state, and returns only alerts that
    change what the farmer should do, plus a transparency list of what was
    suppressed.

    NOTE — M3 dependency: this endpoint currently reads farm context from
    :mod:`app.services.mock_farm_state`, which only knows the hardcoded
    ``GOLDEN_FARMLAND_ID``. Real farmlands return 404 until Module 3 exposes
    a farm-state HTTP API and this endpoint is wired to it. See
    ``docs/m4-contract-proposal.md`` for the planned integration.
    """
    farm = _get_weather_farm(db, farmland_id, farmer_id)

    weather = fetch_weather(farm.latitude, farm.longitude)
    result = run_suppression(weather, farm)
    return _build_assessment(farm, weather, result)


@router.get("/assessment/{farmland_id}/demo", response_model=WeatherAssessmentOut)
def get_weather_assessment_demo(
    farmland_id: uuid.UUID,
    rain_mm: float = Query(
        48.0, description="Mock forecast rainfall (mm) for tomorrow, to drive the demo."
    ),
    with_irrigation_task: bool = Query(
        True,
        description=(
            "Golden Farm variant: True keeps the irrigation task (alert fires); "
            "False removes it (same weather is suppressed)."
        ),
    ),
) -> WeatherAssessmentOut:
    """Offline suppression demo using mock weather (no upstream calls).

    Demonstrates the core principle deterministically: identical weather yields
    an alert when an irrigation task exists and is suppressed when it does not.
    Works without a network or running providers.
    """
    if farmland_id != mock_farm_state.GOLDEN_FARMLAND_ID:
        raise HTTPException(
            status_code=404,
            detail="demo only available for the Golden Farm farmland id",
        )
    farm = (
        mock_farm_state.golden_farm_with_irrigation()
        if with_irrigation_task
        else mock_farm_state.golden_farm_without_irrigation()
    )
    mock_weather = {
        "coordinates": {"latitude": farm.latitude, "longitude": farm.longitude},
        "forecast": {
            "state": "available",
            "data": {
                "daily": [
                    {
                        "date": date.today().isoformat(),
                        "precipitation_mm": rain_mm,
                        "temperature_max_c": 31.0,
                        "temperature_min_c": 24.0,
                        "wind_speed_max_kmh": 12.0,
                        "precipitation_probability_percent": 90,
                    }
                ]
            },
        },
        "nasa_power": {"state": "unavailable", "reason": "demo_mode"},
    }
    result = run_suppression(mock_weather, farm)
    return _build_assessment(farm, mock_weather, result)


@router.get("/raw/{farmland_id}")
def get_raw_weather(
    farmland_id: uuid.UUID, db: DbSession, farmer_id: CurrentFarmerId
) -> dict[str, Any]:
    """Debug-only raw provider payload (NOT a farmer-facing endpoint).

    Exposed for development/inspection. The farmer-facing surface is
    ``/assessment`` which only returns actionable alerts.
    """
    farm = _get_weather_farm(db, farmland_id, farmer_id)
    try:
        return fetch_weather(farm.latitude, farm.longitude)
    except WeatherProviderError as exc:
        raise HTTPException(status_code=502, detail=f"weather providers failed: {exc}") from exc


@router.get("/field-conditions/{farmland_id}")
def get_field_conditions(
    farmland_id: uuid.UUID, db: DbSession, farmer_id: CurrentFarmerId
) -> dict[str, Any]:
    """Soil wetness (NASA POWER) and NDVI greenness (NASA MODIS) for the farm.

    Uses the saved pin when there is one, otherwise the district's label point
    (``location_basis`` says which). Each source is wrapped in
    ``{"state": "available" | "unavailable", ...}`` so one upstream outage never
    hides the other. Context only: it does not feed the rotation order or alerts.
    """
    farmland = db.scalar(
        select(Farmland).where(Farmland.id == farmland_id, Farmland.farmer_id == farmer_id)
    )
    if farmland is None:
        raise HTTPException(status_code=404, detail="Farmland not found")
    if farmland.latitude is not None and farmland.longitude is not None:
        lat, lon, basis = float(farmland.latitude), float(farmland.longitude), "farm_pin"
    else:
        centre = district_centre(farmland.district)
        if centre is None:
            raise HTTPException(
                status_code=422,
                detail="Choose the farm's district or save its location to see field conditions.",
            )
        (lat, lon), basis = centre, "district_centre"
    result = fetch_field_conditions(lat, lon)
    result["location_basis"] = basis
    result["district"] = farmland.district
    return result
