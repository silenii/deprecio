"""Analytics and comparison HTTP contracts."""

import inspect
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from deprecio.api.dependencies import get_specs_provider, get_store_offer_repository
from deprecio.store_offers import SQLiteStoreOfferRepository, StoreOfferSummary
from deprecio.api.models import (
    AnalogResponse,
    AnalyticsDeviceResponse,
    CompareResponse,
    MarketCardResponse,
    MarketStatsResponse,
)
from deprecio.core.analytics_defaults import device_msrp_rub
from deprecio.core.metrics import calculate_depreciation_drop, calculate_residual_value
from deprecio.forecast.calculator import generate_price_forecast
from deprecio.models.device import Device
from deprecio.providers.base import BaseSpecsProvider
from deprecio.providers.exceptions import DeviceNotFoundError, MarketDataUnavailableError

router = APIRouter(prefix="/analytics", tags=["analytics"])
Provider = Annotated[BaseSpecsProvider, Depends(get_specs_provider)]


class UsedOfferCatalogResponse(BaseModel):
    results: list[StoreOfferSummary]
    next_offset: int | None


@router.get("/used-offers", response_model=UsedOfferCatalogResponse)
def browse_used_offers(
    repository: Annotated[SQLiteStoreOfferRepository, Depends(get_store_offer_repository)],
    budget_rub: Annotated[int | None, Query(ge=1, le=10_000_000)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 12,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> UsedOfferCatalogResponse:
    offers = repository.browse(budget_rub=budget_rub, limit=limit + 1, offset=offset)
    return UsedOfferCatalogResponse(
        results=offers[:limit], next_offset=offset + limit if len(offers) > limit else None,
    )


async def _market(provider: BaseSpecsProvider, device: Device) -> MarketStatsResponse | None:
    getter = getattr(provider, "get_market_stats", None)
    if getter is None:
        return None
    stats = getter(device)
    if inspect.isawaitable(stats):
        stats = await stats
    if stats is None:
        return None
    count = stats.clean_listings_count
    return MarketStatsResponse(
        median_price_rub=stats.median_price_rub if count else None,
        min_price_rub=stats.min_price_rub if count else None,
        p25_price_rub=stats.p25_price_rub if count else None,
        p75_price_rub=stats.p75_price_rub if count else None,
        max_price_rub=stats.max_price_rub if count else None,
        listings_count=count,
        unknown_condition_count=getattr(stats, "unknown_condition_count", 0),
        memory_configuration=getattr(stats, "memory_configuration", None),
        condition_medians=getattr(stats, "condition_medians", {}),
        updated_at=stats.updated_at,
    )


async def _device_response(
    provider: BaseSpecsProvider,
    device: Device,
    *,
    tolerate_market_unavailable: bool = False,
) -> AnalyticsDeviceResponse:
    msrp = device_msrp_rub(device)
    try:
        market = await _market(provider, device)
    except MarketDataUnavailableError:
        if not tolerate_market_unavailable:
            raise
        market = None
    current = market.median_price_rub if market and market.listings_count else None
    forecast_summary = None
    if current is not None:
        forecast_summary = generate_price_forecast(device, current, 12).summary_verdict
    return AnalyticsDeviceResponse(
        model_id=device.model_id,
        name=device.name,
        brand=device.brand,
        tier=device.lineage.tier,
        estimated_fields=device.estimated_fields,
        characteristics={"chipset": device.chipset, "series": device.lineage.series,
                         "editions": [edition.edition_type for edition in device.editions]},
        msrp_rub=msrp,
        current_price_rub=current,
        residual_value_percent=calculate_residual_value(current, msrp) if current is not None else None,
        depreciation_drop_percent=calculate_depreciation_drop(current, msrp) if current is not None else None,
        forecast_summary=forecast_summary,
        forecast_is_heuristic=forecast_summary is not None,
        market_stats=market,
    )


def _get_device(provider: BaseSpecsProvider, model_id: str) -> Device:
    try:
        return provider.get_device(model_id)
    except DeviceNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Device not found") from exc


@router.get("/compare", response_model=CompareResponse, responses={404: {"model": dict}, 422: {"model": dict}})
async def compare_devices(
    model_ids: Annotated[list[str], Query(min_length=2, max_length=5, description="2-5 model IDs")],
    provider: Provider,
) -> CompareResponse:
    devices = [_get_device(provider, model_id) for model_id in model_ids]
    return CompareResponse(devices=[await _device_response(provider, device) for device in devices])


@router.get("/analogs/{model_id}", response_model=AnalogResponse)
async def find_analogs(
    model_id: str,
    provider: Provider,
    tier: str | None = Query(None, description="Override target tier"),
    budget_min_rub: float | None = Query(None, ge=0),
    budget_max_rub: float | None = Query(None, ge=0),
    limit: int = Query(10, ge=1, le=100),
) -> AnalogResponse:
    source = _get_device(provider, model_id)
    if budget_min_rub is not None and budget_max_rub is not None and budget_min_rub > budget_max_rub:
        raise HTTPException(status_code=400, detail="budget_min_rub не может быть больше budget_max_rub")
    target_tier = tier or source.lineage.tier
    candidates = [device for device in provider.search_devices("") if device.lineage.tier.lower() == target_tier.lower()]
    candidates = [device for device in candidates if device.model_id != source.model_id]
    responses: list[AnalyticsDeviceResponse] = []
    if budget_min_rub is None and budget_max_rub is None:
        responses = [await _device_response(provider, device) for device in candidates[:limit]]
    else:
        # Budget searches use only fresh snapshots, so one request cannot trigger
        # a fan-out of external marketplace scraping across the whole catalog.
        getter = getattr(provider, "get_cached_market_stats", None)
        if getter is None:
            getter = getattr(provider, "get_market_stats", None)
        for device in candidates:
            if getter is None:
                break
            stats = getter(device)
            if inspect.isawaitable(stats):
                stats = await stats
            price = getattr(stats, "median_price_rub", 0) if stats else 0
            count = getattr(stats, "clean_listings_count", 0) if stats else 0
            if not count or not price:
                continue
            if budget_min_rub is not None and price < budget_min_rub:
                continue
            if budget_max_rub is not None and price > budget_max_rub:
                continue
            responses.append(await _device_response(provider, device))
            if len(responses) >= limit:
                break
    return AnalogResponse(source_model_id=model_id, results=responses, total=len(responses))


@router.get("/devices/{model_id}/market", response_model=MarketCardResponse)
async def market_card(model_id: str, provider: Provider) -> MarketCardResponse:
    device = _get_device(provider, model_id)
    market = await _market(provider, device)
    if market is None:
        market = MarketStatsResponse(median_price_rub=None, min_price_rub=None, p25_price_rub=None,
                                     p75_price_rub=None, max_price_rub=None, listings_count=0, updated_at=None)
    return MarketCardResponse(model_id=device.model_id, model_name=device.name, market_stats=market)


@router.get("/devices/{model_id}/used-offers")
def used_store_offers(
    model_id: str,
    provider: Provider,
    repository: Annotated[SQLiteStoreOfferRepository, Depends(get_store_offer_repository)],
) -> dict:
    """Return current used-store offers separately from private-market statistics."""
    device = _get_device(provider, model_id)
    offers = repository.list(device.model_id)
    return {"model_id": device.model_id, "source": "podlovi", "offers": [offer.model_dump(mode="json") for offer in offers]}
