import asyncio
import json

import httpx

from deprecio.harvester import podlovi


def _run(coroutine):
    loop = asyncio.SelectorEventLoop()
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.close()


def test_product_matching_and_memory_parsing(sample_device):
    assert podlovi._normalise("Xiaomi 14+ — ЗЕЛЁНЫЙ") == "xiaomi 14 plus зеленый"
    assert podlovi._matches_device("Смартфон Xiaomi 14 12/256GB", sample_device)
    assert not podlovi._matches_device("Смартфон Xiaomi 14 Pro", sample_device)
    assert not podlovi._matches_device("Подборка 14: Xiaomi 14 Pro", sample_device)
    assert podlovi._memory_from_url("https://podlovi.ru/m/12-256-gb/") == "12/256 ГБ"
    assert podlovi._memory_from_url("https://podlovi.ru/m/xiaomi-14-256gb/") == "256 ГБ"
    assert podlovi._memory_from_url("https://podlovi.ru/m/xiaomi-14/") is None


def test_product_listing_parsing_deduplicates_and_rejects_ambiguous_names(sample_device):
    html = """
    <article class="shelf-tile"><a class="shelf-name" href="/m/xiaomi-14-12-256gb/">Xiaomi 14</a><span class="shelf-specs">12/256 ГБ</span></article>
    <article class="shelf-tile"><a class="shelf-name" href="/m/xiaomi-14-12-256gb/">Xiaomi 14</a></article>
    <article class="shelf-tile"><a class="shelf-name" href="/m/xiaomi-14-pro/">Xiaomi 14 Pro</a></article>
    <article class="shelf-tile"><a class="shelf-name">Xiaomi 14</a></article>
    <article class="shelf-tile"><span class="shelf-name">Xiaomi 14</span></article>
    """

    pages = podlovi._product_pages(html, [sample_device])

    assert pages[sample_device.model_id] == [
        ("Xiaomi 14", "https://podlovi.ru/m/xiaomi-14-12-256gb/", "12/256 ГБ")
    ]


def test_sitemap_parsing_accepts_only_same_host_product_pages(sample_device):
    sitemap = b"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://podlovi.ru/m/xiaomi-14-256gb/</loc></url>
      <url><loc>https://podlovi.ru/blog/xiaomi-14/</loc></url>
      <url><loc>https://other.example/m/xiaomi-14/</loc></url>
      <url><loc>https://podlovi.ru/m/xiaomi-14-pro/</loc></url>
    </urlset>"""

    pages = podlovi._sitemap_pages([sitemap], [sample_device])

    assert pages[sample_device.model_id] == [
        (sample_device.name, "https://podlovi.ru/m/xiaomi-14-256gb/", "256 ГБ")
    ]


def test_used_offer_parser_filters_jsonld_and_normalizes_store_offers(sample_device):
    product = {
        "@type": "Product",
        "offers": {
            "offers": [
                {
                    "itemCondition": {"@id": podlovi.USED_CONDITION},
                    "priceCurrency": "RUB",
                    "availability": "https://schema.org/InStock",
                    "price": "34990",
                    "seller": {"name": "Комиссионка"},
                    "url": "https://seller.example/item/1",
                },
                {"itemCondition": podlovi.USED_CONDITION, "priceCurrency": "USD", "price": 1},
                {"itemCondition": podlovi.USED_CONDITION, "priceCurrency": "RUB", "availability": "OutOfStock", "price": 1},
                {"itemCondition": "NewCondition", "priceCurrency": "RUB", "price": 1},
                {"itemCondition": podlovi.USED_CONDITION, "priceCurrency": "RUB", "price": "bad"},
                {"itemCondition": podlovi.USED_CONDITION, "priceCurrency": "RUB", "price": 1, "url": "http://seller.example"},
                {"itemCondition": podlovi.USED_CONDITION, "priceCurrency": "RUB", "price": "34990", "availability": ""},
            ]
        },
    }
    html = (
        '<script type="application/ld+json">not json</script>'
        '<script type="application/ld+json">[]</script>'
        '<script type="application/ld+json">{"@type":"Offer"}</script>'
        f'<script type="application/ld+json">{json.dumps(product)}</script>'
    )

    offers = podlovi._used_offers(
        html, sample_device.model_id, sample_device.name,
        "https://podlovi.ru/m/xiaomi-14/", "12/256 ГБ",
    )

    assert len(offers) == 2
    assert all(offer.price_rub == 34990 for offer in offers)
    assert offers[0].merchant == "Комиссионка"
    assert offers[0].seller_url == "https://seller.example/item/1"
    assert offers[1].merchant == "Магазин"
    assert offers[1].seller_url == "https://podlovi.ru/m/xiaomi-14/"
    assert offers[1].memory_configuration == "12/256 ГБ"


class _Response:
    def __init__(self, content: str | bytes):
        self.content = content.encode() if isinstance(content, str) else content
        self.text = self.content.decode()

    def raise_for_status(self):
        return None


def test_harvest_podlovi_collects_listing_and_sitemap_pages(sample_device, monkeypatch):
    product_url = "https://podlovi.ru/m/xiaomi-14-12-256gb/"
    listing = (
        '<article class="shelf-tile"><a class="shelf-name" href="/m/xiaomi-14-12-256gb/">Xiaomi 14</a></article>'
    )
    sitemap_index = (
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<sitemap><loc>https://podlovi.ru/sitemap-products.xml</loc></sitemap>'
        '<sitemap><loc>https://other.example/sitemap.xml</loc></sitemap>'
        '</sitemapindex>'
    )
    sitemap = (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f'<url><loc>{product_url}</loc></url></urlset>'
    )
    detail = '<script type="application/ld+json">' + json.dumps({
        "@type": "Product",
        "offers": {"offers": [{
            "itemCondition": podlovi.USED_CONDITION,
            "priceCurrency": "RUB",
            "price": "34990",
            "url": product_url,
        }]},
    }) + '</script>'
    responses = {
        podlovi.LIST_URL: listing,
        podlovi.SITEMAP_URL: sitemap_index,
        "https://podlovi.ru/sitemap-products.xml": sitemap,
        product_url: detail,
    }
    client_calls = []

    class Client:
        def __init__(self, **kwargs):
            client_calls.append(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, url):
            return _Response(responses[url])

    class Repository:
        def __init__(self):
            self.replaced = []

        def replace_source_offers(self, model_id, source, offers):
            self.replaced.append((model_id, source, offers))

    repository = Repository()
    monkeypatch.setattr(podlovi.httpx, "AsyncClient", Client)

    async def run():
        return await podlovi.harvest_podlovi([sample_device], repository)

    result = _run(run())

    assert result == {"matched_models": 1, "offers": 1, "errors": 0}
    assert len(client_calls) == 2  # one index session and one fresh product session
    assert repository.replaced[0][:2] == (sample_device.model_id, "podlovi")
    assert repository.replaced[0][2][0].price_rub == 34990


def test_harvest_podlovi_keeps_old_data_when_detail_fetch_fails(sample_device, monkeypatch):
    listing = (
        '<article class="shelf-tile"><a class="shelf-name" href="/m/xiaomi-14/">Xiaomi 14</a></article>'
    )
    responses = {podlovi.LIST_URL: listing, podlovi.SITEMAP_URL: "<urlset/>"}

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, url):
            if url == "https://podlovi.ru/m/xiaomi-14/":
                raise httpx.TimeoutException("timed out")
            return _Response(responses[url])

    class Repository:
        replaced = False

        def replace_source_offers(self, *_args):
            self.replaced = True

    repository = Repository()
    monkeypatch.setattr(podlovi.httpx, "AsyncClient", Client)
    result = _run(podlovi.harvest_podlovi([sample_device], repository))

    assert result == {"matched_models": 0, "offers": 0, "errors": 1}
    assert repository.replaced is False
