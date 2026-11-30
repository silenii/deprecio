import csv
import json

import pytest

from deprecio.harvester.avito_csv import import_avito_csv
from deprecio.harvester.avito_scraper import AvitoScraper
from deprecio.providers.cached_provider import CachedSpecsProvider


def write_csv(path, rows, delimiter=","):
    columns = [
        "model_id", "listing_id", "title", "price_rub", "url", "condition",
        "city", "detected_edition", "ram_gb", "storage_gb", "published_at",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def listing(**overrides):
    row = {
        "model_id": "xiaomi-14",
        "listing_id": "123456789",
        "title": "Xiaomi 14 12/256",
        "price_rub": "50000",
        "url": "https://www.avito.ru/moskva/telefony/xiaomi_14_123456789",
        "condition": "EXCELLENT",
        "city": "Москва",
        "detected_edition": "EAC_ROSTEST",
        "ram_gb": "12",
        "storage_gb": "256",
        "published_at": "2026-11-28",
    }
    row.update(overrides)
    if "listing_id" in overrides and "url" not in overrides:
        row["url"] = f"https://www.avito.ru/moskva/telefony/xiaomi_14_{row['listing_id']}"
    return row


def test_import_validates_then_saves_grouped_real_avito_listings(tmp_path, sample_device):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(), listing(listing_id="987654321", price_rub="45 500")])

    class Provider:
        def get_device(self, model_id):
            assert model_id == sample_device.model_id
            return sample_device

    snapshot_dir = tmp_path / "snapshots"
    result = import_avito_csv(csv_path, Provider(), base_dir=snapshot_dir)

    assert result == {"status": "ok", "dry_run": False, "imported": 2, "models": {"xiaomi-14": 2}}
    from deprecio.harvester.generator import SnapshotGenerator

    saved = SnapshotGenerator.load_snapshot("xiaomi-14", base_dir=snapshot_dir)
    assert saved is not None
    assert len(saved) == 2
    assert saved[1].price_rub == 45500


@pytest.mark.asyncio
async def test_imported_snapshot_flows_through_market_aggregator_without_network(
    tmp_path, monkeypatch, sample_device
):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(), listing(listing_id="987654321", price_rub="45000")])

    class Catalog:
        def get_device(self, _model_id):
            return sample_device

    monkeypatch.setenv("SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setenv("DEPRECIO_STATE_DIR", str(tmp_path / "state"))
    catalog = tmp_path / "catalog.json"
    catalog.write_text(json.dumps([sample_device.model_dump(mode="json")]), encoding="utf-8")
    import_avito_csv(csv_path, Catalog())

    async def unexpected_network(_scraper, *_args, **_kwargs):
        raise AssertionError("fresh imported snapshot must avoid the network")

    monkeypatch.setattr(AvitoScraper, "fetch_and_convert", unexpected_network)
    provider = CachedSpecsProvider(
        cache_dir=tmp_path / "device-cache",
        catalog_file=catalog,
        global_db_file=tmp_path / "missing.db",
    )
    stats = await provider.get_market_stats(sample_device)

    assert stats.clean_listings_count == 2
    assert stats.median_price_rub == 47500


def test_dry_run_does_not_write_snapshots(tmp_path, monkeypatch, sample_device):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing()])
    snapshot_dir = tmp_path / "snapshots"
    monkeypatch.setenv("SNAPSHOT_DIR", str(snapshot_dir))

    class Provider:
        def get_device(self, _model_id):
            return sample_device

    result = import_avito_csv(csv_path, Provider(), dry_run=True)

    assert result["dry_run"] is True
    assert not snapshot_dir.exists()


def test_import_accepts_excel_semicolon_and_russian_price_format(tmp_path, sample_device):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(price_rub="45 500,00")], delimiter=";")

    class Provider:
        def get_device(self, _model_id):
            return sample_device

    snapshot_dir = tmp_path / "snapshots"
    result = import_avito_csv(csv_path, Provider(), base_dir=snapshot_dir)

    assert result["imported"] == 1
    from deprecio.harvester.generator import SnapshotGenerator

    saved = SnapshotGenerator.load_snapshot("xiaomi-14", base_dir=snapshot_dir)
    assert saved is not None
    assert saved[0].price_rub == 45500


def test_import_rejects_ambiguous_thousands_separator(tmp_path, sample_device):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(price_rub="50,000")])

    class Provider:
        def get_device(self, _model_id):
            return sample_device

    with pytest.raises(ValueError, match="ambiguous price_rub"):
        import_avito_csv(csv_path, Provider(), dry_run=True)


def test_import_rejects_dot_thousands_separator(tmp_path, sample_device):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(price_rub="50.000")])

    class Provider:
        def get_device(self, _model_id):
            return sample_device

    with pytest.raises(ValueError, match="ambiguous or invalid price_rub"):
        import_avito_csv(csv_path, Provider(), dry_run=True)


def test_import_rejects_same_avito_item_assigned_to_two_models(tmp_path, sample_device):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(), listing(model_id="another-model")])

    class Provider:
        def get_device(self, _model_id):
            return sample_device

    with pytest.raises(ValueError, match="duplicate Avito listing_id"):
        import_avito_csv(csv_path, Provider(), dry_run=True)


@pytest.mark.parametrize(
    "override, error",
    [
        ({"url": "https://example.com/item"}, "avito.ru"),
        ({"listing_id": "not-numeric"}, "numeric Avito item ID"),
        ({"url": "https://www.avito.ru/item/987"}, "listing_id must appear"),
        ({"price_rub": "0"}, "positive finite number"),
        ({"published_at": "2099-01-01"}, "cannot be in the future"),
        ({"condition": "UNKNOWN"}, "used listing"),
        ({"storage_gb": ""}, "must be supplied together"),
    ],
)
def test_import_rejects_unreliable_or_invalid_rows(tmp_path, sample_device, override, error):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(**override)])

    class Provider:
        def get_device(self, _model_id):
            return sample_device

    with pytest.raises(ValueError, match=error):
        import_avito_csv(csv_path, Provider(), dry_run=True)


def test_import_rejects_unknown_model_before_writing(tmp_path):
    csv_path = tmp_path / "offers.csv"
    write_csv(csv_path, [listing(model_id="not-in-catalog")])

    class Provider:
        def get_device(self, _model_id):
            from deprecio.providers.exceptions import DeviceNotFoundError

            raise DeviceNotFoundError("not found")

    with pytest.raises(ValueError, match="unknown model_id"):
        import_avito_csv(csv_path, Provider())
