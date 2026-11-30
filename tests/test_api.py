"""HTTP API tests."""

from pathlib import Path

from fastapi.testclient import TestClient

from deprecio.api.dependencies import get_specs_provider
from deprecio.api.routes.devices import featured_devices
from deprecio.api.main import app, avito_import_template


def test_fastapi_application_starts():
    """The application imports and exposes its health endpoint."""
    routes = {path for route in app.routes if (path := getattr(route, "path", None))}

    assert app.title == "Deprecio API"
    assert "/health" in routes
    assert "/api/v1/devices/featured" in app.openapi()["paths"]


def test_analytics_client_is_served():
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert "Deprecio — аналитика смартфонов" in response.text
    assert "/frontend/favicon.svg" in response.text


def test_avito_import_template_is_downloadable():
    response = avito_import_template()
    paths = {route.path for route in app.routes if hasattr(route, "path")}

    assert "/api/v1/market/import-template" in paths
    template_path = Path(response.path)
    assert template_path.name == "avito-listings.csv"
    assert template_path.parent.name == "templates"
    assert template_path.parent.parent.name == "data"
    assert response.media_type == "text/csv"
    assert response.headers["content-type"].startswith("text/csv")
    assert "avito-listings.csv" in response.headers["content-disposition"]
    assert Path(response.path).read_text(encoding="utf-8").startswith(
        "model_id,listing_id,title,price_rub,url,condition"
    )


def test_featured_devices_returns_a_limited_catalog_sample(sample_device):
    class Provider:
        def search_devices(self, query):
            assert query == ""
            return [sample_device] * 5

    assert featured_devices(Provider(), limit=3) == [sample_device] * 3


def test_analytics_client_assets_are_served():
    client = TestClient(app)
    assert client.get("/frontend/app.js").status_code == 200
    assert client.get("/frontend/styles.css").status_code == 200


class FakeProvider:
    def __init__(self, device):
        self.device = device

    def get_device(self, model_id):
        if model_id != self.device.model_id:
            from deprecio.providers.exceptions import DeviceNotFoundError

            raise DeviceNotFoundError(model_id)
        return self.device

    def search_devices(self, query):
        return [self.device] if query.lower() in self.device.name.lower() else []


class MarketProvider(FakeProvider):
    def __init__(self, devices, prices):
        self.devices = {device.model_id: device for device in devices}
        self.device = devices[0]
        self.prices = prices

    def search_devices(self, query):
        return list(self.devices.values())

    def get_device(self, model_id):
        return self.devices[model_id]

    async def get_market_stats(self, device):
        from deprecio.harvester.models import MarketStats

        price = self.prices.get(device.model_id)
        return MarketStats(model_id=device.model_id, model_name=device.name,
                           median_price_rub=price or 0, clean_listings_count=1 if price else 0)


def test_device_search_and_card(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        client = TestClient(app)
        search = client.get("/api/v1/devices/search", params={"query": "Xiaomi 14"})
        card = client.get("/api/v1/devices/xiaomi-14")
        assert search.status_code == 200
        assert search.json()[0]["model_id"] == "xiaomi-14"
        assert card.status_code == 200
        assert card.json()["name"] == "Xiaomi 14"
    finally:
        app.dependency_overrides.clear()


def test_forecast_endpoint(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get(
            "/api/v1/forecast/xiaomi-14",
            params={"current_price_rub": 70000, "months_horizon": 2},
        )
        assert response.status_code == 200
        assert len(response.json()["points"]) == 2
        assert response.json()["points"][0]["predicted_rv_percent"] < 100
        assert response.json()["is_heuristic"] is True
    finally:
        app.dependency_overrides.clear()


def test_missing_device_returns_404(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get("/api/v1/devices/missing")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_default_provider_searches_existing_catalog_without_override():
    response = TestClient(app).get("/api/v1/devices/search", params={"query": "Xiaomi 14"})

    assert response.status_code == 200
    assert any(device["model_id"] == "xiaomi-14" for device in response.json())


def test_default_provider_returns_device_card_without_override():
    response = TestClient(app).get("/api/v1/devices/xiaomi-14")

    assert response.status_code == 200
    assert response.json()["model_id"] == "xiaomi-14"


def test_default_provider_returns_404_for_unknown_device_without_override():
    response = TestClient(app).get("/api/v1/devices/not-in-catalog")

    assert response.status_code == 404
    assert response.json() == {"code": "not_found", "message": "Device not found"}


def test_health_check():
    response = TestClient(app).get("/health")

    assert response.status_code in (200, 207)
    data = response.json()
    assert "status" in data
    assert data["status"] in ("ok", "degraded")
    assert "checks" in data
    assert "cache_write" in data["checks"]


def test_empty_search_is_rejected():
    response = TestClient(app).get("/api/v1/devices/search", params={"query": ""})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_search_query_length_is_limited():
    response = TestClient(app).get("/api/v1/devices/search", params={"query": "x" * 101})

    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_forecast_negative_price_returns_bad_request(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get(
            "/api/v1/forecast/xiaomi-14", params={"current_price_rub": -1}
        )
        assert response.status_code == 400
        assert response.json()["code"] == "http_error"
    finally:
        app.dependency_overrides.clear()


def test_forecast_too_large_horizon_returns_bad_request(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get(
            "/api/v1/forecast/xiaomi-14",
            params={"current_price_rub": 70000, "months_horizon": 121},
        )
        assert response.status_code == 400
        assert response.json()["code"] == "http_error"
    finally:
        app.dependency_overrides.clear()


def test_unknown_forecast_device_returns_not_found(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get(
            "/api/v1/forecast/missing", params={"current_price_rub": 70000}
        )
        assert response.status_code == 404
        assert response.json() == {"code": "not_found", "message": "Device not found"}
    finally:
        app.dependency_overrides.clear()


def test_compare_endpoint_returns_normalized_analytics(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get(
            "/api/v1/analytics/compare", params=[("model_ids", "xiaomi-14"), ("model_ids", "xiaomi-14")]
        )
        assert response.status_code == 200
        assert response.json()["devices"][0]["msrp_rub"] == 89990
        assert response.json()["devices"][0]["current_price_rub"] is None
        assert response.json()["devices"][0]["estimated_fields"] == []
    finally:
        app.dependency_overrides.clear()


def test_analytics_unknown_model_returns_not_found(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get(
            "/api/v1/analytics/compare", params=[("model_ids", "missing"), ("model_ids", "xiaomi-14")]
        )
        assert response.status_code == 404
        assert response.json() == {"code": "not_found", "message": "Device not found"}
    finally:
        app.dependency_overrides.clear()


def test_compare_endpoint_rejects_too_many_models():
    response = TestClient(app).get(
        "/api/v1/analytics/compare", params=[("model_ids", str(index)) for index in range(6)]
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


def test_market_card_returns_empty_market_data(sample_device):
    app.dependency_overrides[get_specs_provider] = lambda: FakeProvider(sample_device)
    try:
        response = TestClient(app).get("/api/v1/analytics/devices/xiaomi-14/market")
        assert response.status_code == 200
        assert response.json()["market_stats"] == {
            "median_price_rub": None,
            "min_price_rub": None,
            "p25_price_rub": None,
            "p75_price_rub": None,
            "max_price_rub": None,
            "listings_count": 0,
            "unknown_condition_count": 0,
            "memory_configuration": None,
            "condition_medians": {},
            "updated_at": None,
        }
    finally:
        app.dependency_overrides.clear()


def test_market_source_failure_returns_503_instead_of_zero_market(sample_device):
    from deprecio.providers.exceptions import MarketDataUnavailableError

    class UnavailableProvider(FakeProvider):
        async def get_market_stats(self, device):
            raise MarketDataUnavailableError("blocked")

    app.dependency_overrides[get_specs_provider] = lambda: UnavailableProvider(sample_device)
    try:
        response = TestClient(app).get("/api/v1/analytics/devices/xiaomi-14/market")
        assert response.status_code == 503
        assert response.json()["code"] == "market_source_unavailable"
    finally:
        app.dependency_overrides.clear()


def test_analog_budget_uses_current_used_market_price(sample_device):
    candidate = sample_device.model_copy(update={"model_id": "candidate", "name": "Candidate 14"})
    app.dependency_overrides[get_specs_provider] = lambda: MarketProvider(
        [sample_device, candidate], {"xiaomi-14": 80000, "candidate": 60000}
    )
    try:
        response = TestClient(app).get(
            "/api/v1/analytics/analogs/xiaomi-14", params={"budget_min_rub": 70000, "budget_max_rub": 90000}
        )
        assert response.status_code == 200
        assert response.json()["results"] == []
    finally:
        app.dependency_overrides.clear()


def test_frontend_exposes_recommendation_and_compare_controls():
    response = TestClient(app).get("/")

    assert response.status_code == 200
    assert 'id="recommendation-form"' in response.text
    assert 'name="budget_min_rub"' in response.text
    assert 'id="compare-selected"' in response.text
    assert 'aria-label=' in response.text


def test_recommendations_smoke_accepts_budget_form_fields(sample_device):
    from tests.test_recommendations import RecommendationProvider

    app.dependency_overrides[get_specs_provider] = lambda: RecommendationProvider(sample_device)
    try:
        response = TestClient(app).post(
            "/api/v1/recommendations",
            json={"budget_min_rub": 50000, "budget_max_rub": 70000, "tier": "Flagship", "brand": "Xiaomi", "limit": 5},
        )
        assert response.status_code == 200
        assert "results" in response.json()
    finally:
        app.dependency_overrides.clear()
