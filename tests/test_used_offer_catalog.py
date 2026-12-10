import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.filters import CommandObject
from fastapi.testclient import TestClient

from deprecio.api.dependencies import get_store_offer_repository
from deprecio.api.main import app
from deprecio.bot.handlers.base import handle_used_offers
from deprecio.store_offers import SQLiteStoreOfferRepository, StoreOffer


def _offer(model_id: str, price: int, age_days: int = 0) -> StoreOffer:
    return StoreOffer(
        model_id=model_id, product_name=model_id.upper(), price_rub=price,
        merchant="Example store", condition="Used",
        product_url=f"https://example.org/{model_id}",
        seller_url=f"https://example.org/{model_id}/{price}",
        observed_at=datetime.now(timezone.utc) - timedelta(days=age_days),
    )


def test_catalog_filters_fresh_offers_groups_models_and_paginates(tmp_path, monkeypatch):
    repository = SQLiteStoreOfferRepository(tmp_path / "offers.db")
    repository.replace_source_offers("android-a", "podlovi", [
        _offer("android-a", 100, age_days=8), _offer("android-a", 23_000), _offer("android-a", 20_000),
    ])
    repository.replace_source_offers("android-b", "podlovi", [_offer("android-b", 21_000)])
    repository.replace_source_offers("iphone", "podlovi", [_offer("iphone", 30_000)])
    monkeypatch.setitem(app.dependency_overrides, get_store_offer_repository, lambda: repository)
    client = TestClient(app)
    url = "/api/v1/analytics/used-offers"

    response = client.get(url, params={"budget_rub": 22_000, "limit": 1})
    assert response.status_code == 200
    data = response.json()
    assert [(r["model_id"], r["min_price_rub"], r["offers_count"]) for r in data["results"]] == [
        ("android-a", 20_000, 1)
    ]
    assert data["next_offset"] == 1
    second = client.get(url, params={"budget_rub": 22_000, "offset": 1, "limit": 1}).json()
    assert [r["model_id"] for r in second["results"]] == ["android-b"]
    assert second["next_offset"] is None
    assert client.get(url, params={"budget_rub": 0}).status_code == 422
    assert client.get(url, params={"budget_rub": 19_000}).json() == {"results": [], "next_offset": None}


def test_telegram_used_command_filters_by_budget(tmp_path, monkeypatch):
    repository = SQLiteStoreOfferRepository(tmp_path / "offers.db")
    repository.replace_source_offers("xiaomi-14", "podlovi", [_offer("xiaomi-14", 39_999)])
    monkeypatch.setattr("deprecio.bot.handlers.base.SQLiteStoreOfferRepository", lambda: repository)
    message = SimpleNamespace(answer=AsyncMock())

    asyncio.run(handle_used_offers(message, CommandObject(command="used", args="40 000")))
    assert "XIAOMI-14 — от 39 999 ₽" in message.answer.await_args.args[0]
    assert message.answer.await_args.kwargs["parse_mode"] is None
    asyncio.run(handle_used_offers(message, CommandObject(command="used", args="39")))
    assert "пока нет" in message.answer.await_args.args[0]
    asyncio.run(handle_used_offers(message, CommandObject(command="used", args="бюджет")))
    assert "Укажите бюджет" in message.answer.await_args.args[0]
