"""Import observed Avito listings from a user-prepared CSV file."""

import csv
import math
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

from deprecio.models.device import Device, EditionType
from deprecio.models.listing import ItemCondition, MarketPlatform, SecondaryListing
from deprecio.providers.exceptions import DeviceNotFoundError
from deprecio.providers.base import BaseSpecsProvider
from deprecio.harvester.generator import SnapshotGenerator

REQUIRED_COLUMNS = {"model_id", "listing_id", "title", "price_rub", "url", "condition"}
USED_CONDITIONS = {
    ItemCondition.LIKE_NEW,
    ItemCondition.EXCELLENT,
    ItemCondition.GOOD,
    ItemCondition.DEFECTIVE,
    ItemCondition.FOR_PARTS,
}


def _optional_int(value: str | None, *, column: str, row: int) -> int | None:
    if not value or not value.strip():
        return None
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"row {row}: {column} must be a whole number") from exc
    if parsed <= 0:
        raise ValueError(f"row {row}: {column} must be positive")
    return parsed


def _parse_price(value: str, row: int) -> float:
    normalized = value.replace("\u00a0", "").replace("\u202f", "").replace("\u2009", "")
    normalized = normalized.replace(" ", "")
    if "," in normalized:
        whole, separator, fraction = normalized.rpartition(",")
        if "." in whole or not separator or not fraction.isdigit() or len(fraction) > 2:
            raise ValueError(f"row {row}: ambiguous price_rub; use spaces for thousands and a dot for decimals")
        normalized = f"{whole}.{fraction}"
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", normalized):
        raise ValueError(f"row {row}: ambiguous or invalid price_rub; use spaces for thousands")
    try:
        price = Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"row {row}: price_rub is not a valid number") from exc
    if not price.is_finite() or price <= 0:
        raise ValueError(f"row {row}: price_rub must be a positive finite number")
    converted = float(price)
    if not math.isfinite(converted):
        raise ValueError(f"row {row}: price_rub is outside the supported range")
    return converted


def _avito_url(value: str, row: int) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme != "https" or parsed.hostname not in {"avito.ru", "www.avito.ru"}:
        raise ValueError(f"row {row}: url must be an HTTPS link on avito.ru")
    return value.strip()


def load_avito_csv(
    input_path: Path,
    provider: BaseSpecsProvider,
) -> tuple[dict[str, Device], dict[str, list[SecondaryListing]]]:
    """Validate every row before returning grouped listings; never partially imports."""
    devices: dict[str, Device] = {}
    grouped: dict[str, list[SecondaryListing]] = defaultdict(list)
    seen_ids: set[str] = set()

    try:
        handle = input_path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise ValueError(f"cannot read CSV file: {input_path}") from exc

    with handle:
        sample = handle.readline()
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(handle, dialect=dialect)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)):
            raise ValueError("CSV contains duplicate column names")
        columns = set(headers)
        missing = REQUIRED_COLUMNS - columns
        if missing:
            raise ValueError(f"missing required columns: {', '.join(sorted(missing))}")

        for row_number, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"row {row_number}: too many CSV columns")
            model_id = (row.get("model_id") or "").strip()
            listing_id = (row.get("listing_id") or "").strip()
            title = (row.get("title") or "").strip()
            if not model_id or not listing_id or not title:
                raise ValueError(f"row {row_number}: model_id, listing_id and title are required")
            if not listing_id.isdecimal():
                raise ValueError(f"row {row_number}: listing_id must be the numeric Avito item ID")
            if model_id not in devices:
                try:
                    devices[model_id] = provider.get_device(model_id)
                except DeviceNotFoundError as exc:
                    raise ValueError(f"row {row_number}: unknown model_id {model_id!r}") from exc

            if listing_id in seen_ids:
                raise ValueError(f"row {row_number}: duplicate Avito listing_id {listing_id!r}")
            seen_ids.add(listing_id)

            try:
                condition = ItemCondition((row.get("condition") or "").strip().upper())
            except ValueError as exc:
                allowed = ", ".join(item.value for item in sorted(USED_CONDITIONS, key=lambda item: item.value))
                raise ValueError(f"row {row_number}: condition must be one of {allowed}") from exc
            if condition not in USED_CONDITIONS:
                raise ValueError(f"row {row_number}: new or unknown condition is not a used listing")

            edition_value = (row.get("detected_edition") or "").strip().upper()
            try:
                edition = EditionType(edition_value) if edition_value else None
            except ValueError as exc:
                raise ValueError(f"row {row_number}: invalid detected_edition {edition_value!r}") from exc

            ram = _optional_int(row.get("ram_gb"), column="ram_gb", row=row_number)
            storage = _optional_int(row.get("storage_gb"), column="storage_gb", row=row_number)
            if (ram is None) != (storage is None):
                raise ValueError(f"row {row_number}: ram_gb and storage_gb must be supplied together")

            published_value = (row.get("published_at") or "").strip()
            try:
                published_at = date.fromisoformat(published_value) if published_value else None
            except ValueError as exc:
                raise ValueError(f"row {row_number}: published_at must use YYYY-MM-DD") from exc
            if published_at and published_at.isoformat() != published_value:
                raise ValueError(f"row {row_number}: published_at must use YYYY-MM-DD")
            if published_at and published_at > date.today():
                raise ValueError(f"row {row_number}: published_at cannot be in the future")

            url = _avito_url(row.get("url") or "", row_number)
            if listing_id not in urlparse(url).path:
                raise ValueError(f"row {row_number}: listing_id must appear in the Avito URL")
            listing = SecondaryListing(
                listing_id=listing_id,
                platform=MarketPlatform.AVITO,
                url=url,
                title=title,
                price_rub=_parse_price(row.get("price_rub") or "", row_number),
                city=(row.get("city") or "Россия").strip() or "Россия",
                model_id=model_id,
                detected_edition=edition,
                ram_gb=ram,
                storage_gb=storage,
                condition=condition,
                published_at=published_at,
            )
            grouped[model_id].append(listing)

    if not grouped:
        raise ValueError("CSV contains no listings")
    return devices, dict(grouped)


def import_avito_csv(
    input_path: Path,
    provider: BaseSpecsProvider,
    *,
    dry_run: bool = False,
    base_dir: Path | None = None,
) -> dict[str, object]:
    """Replace each included model's active snapshot with validated Avito rows."""
    devices, grouped = load_avito_csv(input_path, provider)
    if not dry_run:
        for model_id, listings in grouped.items():
            SnapshotGenerator.save_snapshot(devices[model_id], listings, base_dir=base_dir)
    return {
        "status": "ok",
        "dry_run": dry_run,
        "imported": sum(map(len, grouped.values())),
        "models": {model_id: len(listings) for model_id, listings in grouped.items()},
    }
