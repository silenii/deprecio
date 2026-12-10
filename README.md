# 📉 Deprecio

Аналитический движок и Telegram-бот для поиска смартфонов, анализа остаточной стоимости и прогнозирования снижения цен на вторичном рынке.

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python)](https://python.org)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## Возможности

- каталог устройств с региональными версиями, характеристиками и комплектациями;
- fuzzy-поиск по бренду, модели и серии;
- очистка и агрегация объявлений рынка;
- расчёт остаточной стоимости, сравнение поколений и прогноз снижения цены;
- Telegram-бот на `aiogram`;
- FastAPI API с маршрутами устройств, истории цен и прогнозов;
- веб-клиент аналитики на vanilla HTML/CSS/JavaScript без отдельного frontend-фреймворка;
- CLI-точка входа `deprecio`.

## Android-клиент

Для Android выбран **React Native + Expo SDK 51 + TypeScript**: этот вариант требует меньше нативной инфраструктуры для существующего REST API, чем Kotlin + Jetpack Compose. Клиент находится в [`mobile/`](mobile/) и не содержит серверной бизнес-логики: MSRP, RV, `listings_count` и `forecast_summary` отображаются из ответов API.

Минимальная поддерживаемая версия Android — **API 23 (Android 6.0)**. Требуются Node.js 18+, npm и Android Studio с эмулятором или подключённым устройством.

```powershell
cd mobile
npm install
# API на хост-машине для Android Emulator:
$env:EXPO_PUBLIC_API_URL = "http://10.0.2.2:8000/api/v1"
npm run android
```

Для физического устройства укажите в `EXPO_PUBLIC_API_URL` LAN-адрес компьютера, например `http://192.168.1.10:8000/api/v1`. Перед запуском API выполните из корня: `poetry run uvicorn deprecio.api.main:app --reload`. Проверка TypeScript: `npm run typecheck`.

Мобильный клиент поддерживает поиск, карточку устройства, сравнение 2–3 устройств, локальное избранное через AsyncStorage, обработку сетевых ошибок с таймаутом 10 секунд, адаптивную нижнюю навигацию и системную светлую/тёмную тему. Авторизация и серверная синхронизация избранного на этом этапе отсутствуют.

В прогнозе `predicted_rv_percent` означает прогнозную цену в процентах от
переданной текущей цены (`current_price_rub`), а не от MSRP. Профиль прогноза
принимает `0 <= brand_decay_monthly_rate < 1`, неотрицательный
`historical_plateau_rv` и положительный `expected_sweet_spot_months`.
Если рассчитанное плато выше текущей цены, оно ограничивается текущей ценой,
поэтому модель не прогнозирует рост стоимости.
Это эвристический сценарий по профилю бренда, а не модель, обученная на истории
сделок. API помечает его полем `is_heuristic`.

## Архитектура

```text
deprecio/
├── api/          FastAPI-приложение и HTTP-маршруты /api/v1
├── bot/          aiogram-бот, конфигурация, зависимости, handlers и keyboards
├── cleaner/      правила фильтрации и санитизации объявлений
├── cli/          консольная точка входа
├── core/         fuzzy-поиск, метрики и аналитические значения по умолчанию
├── forecast/     расчёты прогноза падения цены
├── harvester/    модели, сбор и агрегация рыночных объявлений
├── models/       доменные Pydantic-модели устройств и объявлений
└── providers/    локальный каталог, кэшированный провайдер и внешние адаптеры
```

`data/` содержит исходные данные и локальный каталог. Изменяемые SQLite-файлы и резервные копии размещаются в `DEPRECIO_STATE_DIR` и `DEPRECIO_BACKUP_DIR` (локальные значения — `.state/` и `backups/`; Docker использует постоянные volumes). При первом запуске с новым каталогом состояния старая база из `data/` переносится без удаления оригинала. Бот запускает Telegram long polling; веб-сайт обслуживает отдельный FastAPI API.

API по умолчанию использует `CachedSpecsProvider`: он читает основной каталог из `data/catalog.json` и при необходимости ищет дополнительные устройства в `data/global_devices.db`. Тесты и интеграции могут заменить его через FastAPI `app.dependency_overrides`.

### API аналитики

| Метод и маршрут | Назначение |
|---|---|
| `GET /api/v1/analytics/compare?model_ids=...` | Сравнение 2-5 устройств: нормализованные характеристики, MSRP, текущая цена, RV, depreciation drop, forecast summary и market stats. |
| `GET /api/v1/analytics/analogs/{model_id}` | Подбор аналогов. Бюджет проверяется по медиане свежего снимка вторичного рынка; кандидаты без такого снимка не включаются. |
| `GET /api/v1/analytics/devices/{model_id}/market` | Рыночная карточка с медианой, ценами по состоянию, основной конфигурацией памяти, количеством объявлений и датой обновления. |
| `GET /api/v1/reports/{model_id}?format=json` | Скачать карточку устройства в `json`, `csv`, `html` или `md`. |
| `GET /api/v1/reports/compare/download?model_ids=...&format=csv` | Скачать сравнение 2-5 устройств. |

Ошибки используют стабильный формат `{"code": "...", "message": "...", "details": null}`. Коды: `not_found`, `http_error`, `validation_error`, `market_source_unavailable`. Ошибка источника рынка возвращает HTTP 503, а не имитирует пустую выдачу.

```bash
curl "http://localhost:8000/api/v1/analytics/compare?model_ids=xiaomi-14&model_ids=xiaomi-14"
curl "http://localhost:8000/api/v1/analytics/analogs/xiaomi-14?tier=Flagship&budget_max_rub=100000&limit=5"
curl "http://localhost:8000/api/v1/analytics/devices/xiaomi-14/market"
```

```powershell
Invoke-RestMethod "http://localhost:8000/api/v1/analytics/compare?model_ids=xiaomi-14&model_ids=xiaomi-14"
Invoke-RestMethod "http://localhost:8000/api/v1/analytics/analogs/xiaomi-14?tier=Flagship&budget_max_rub=100000&limit=5"
Invoke-RestMethod "http://localhost:8000/api/v1/analytics/devices/xiaomi-14/market"
```

Отчёты содержат только публичные рассчитанные поля, версию формата и UTC-время
формирования. Примеры скачивания:

```bash
curl -OJ "http://localhost:8000/api/v1/reports/xiaomi-14?format=json"
curl -OJ "http://localhost:8000/api/v1/reports/compare/download?model_ids=xiaomi-14&model_ids=oneplus-12&format=html"
deprecio report-export --model-id xiaomi-14 --format csv --output report.csv
deprecio report-export --model-id xiaomi-14 --model-id oneplus-12 --format md
```

Стек: Python 3.11+, Pydantic, FastAPI, aiogram, pytest, Ruff и Docker.

### Веб-клиент аналитики

Отдельный frontend-стек в проекте ранее не был выбран: отсутствуют `package.json`,
Node-зависимости и frontend-сборщик. Поэтому клиент реализован как небольшой
vanilla HTML/CSS/JavaScript в `frontend/`, который FastAPI отдаёт по адресу `/`.
Он использует существующие схемы API без дублирования расчётов. Результат поиска
сохраняется в `?q=...`, карточка устройства в `?device=...`; обе ссылки можно
передавать другим пользователям.

Запуск веб-клиента локально:

```powershell
.venv/Scripts/python.exe -m uvicorn deprecio.api.main:app --reload
# открыть http://127.0.0.1:8000/
```

Клиент показывает состояния загрузки, пустого результата, ошибки API и отсутствующих
market data. График истории строится из поля `chart` маршрута price-history, а
прогноз и сравнение используют соответствующие существующие API-маршруты.

## Структура `data/`

| Путь | Назначение |
|---|---|
| `data/catalog.json` | Исходный демонстрационный каталог: `model_id`, бренд, серия, чипсет, региональные editions, аппаратные особенности, комплектации, варианты памяти и профиль прогноза. |
| `data/global_devices.db` | Предсобранная SQLite-база глобального каталога для быстрого локального поиска без внешних источников. |
| `.state/price_history.db` | SQLite-хранилище исторических снимков рыночных цен, создаётся автоматически при первом обращении API. |
| `.state/price_alerts.db` | Подписки Telegram на изменение цены. |
| `.state/favorites.db` | Избранные устройства Telegram-пользователей. |
| `data/modern_supplement.json` | Дополнительный набор современных моделей для пополнения каталога. |
| `data/templates/device_template.yaml` | Шаблон YAML для добавления нового устройства. |

Скрипты `scripts/build_global_db.py` и `scripts/patch_db.py` предназначены для сборки и обновления SQLite-базы. Бинарную базу не следует редактировать вручную.

Проверка каталога выполняется командой `deprecio catalog-diagnose --json`; при любой ошибке она завершается с кодом `1`. Чтобы добавить или обновить избранные модели в уже собранной глобальной SQLite-базе, выполните `python scripts/build_global_db.py --merge-catalog data/catalog.json --output data/global_devices.db`. Команда сохраняет остальные модели, обновляет полнотекстовый индекс и атомарно заменяет базу после проверки целостности. Режим `--catalog` создаёт отдельную базу только из указанного JSON-каталога; не используйте его поверх глобальной базы, если требуется сохранить остальные модели.

## Запуск через Poetry

Требуется Python 3.11 или новее и Poetry.

```bash
poetry install
poetry run python -m deprecio.bot.main
```

Перед запуском создайте `.env` из `.env.example` и укажите токен Telegram:

```bash
cp .env.example .env
# DEPRECIO_BOT_TOKEN=...
```

Проверка API локально:

```bash
poetry run uvicorn deprecio.api.main:app --reload
```

## Production checklist

- задайте `DEPRECIO_BOT_TOKEN` только через secret-хранилище, не через репозиторий или логи;
- задайте `DEPRECIO_RATE_LIMIT` (по умолчанию 60 запросов в минуту на IP);
- задайте `DEPRECIO_BACKUP_KEEP` и `DEPRECIO_BACKUP_INTERVAL_SEC`, а каталог `backups/` включите в защищённое локальное хранилище;
- проверьте `CATALOG_FILE`, `GLOBAL_DB_FILE`, `CACHE_DIR` и права записи процесса;
- используйте `LOG_FORMAT=json`, `LOG_LEVEL=INFO` или строже и не помещайте токены в сообщения логов;
- перед production-запуском выполните `deprecio backup --all`, `pytest` и `ruff`;
- endpoint `/metrics` отдаёт Prometheus text exposition и должен быть доступен только доверенной сети или через защищённый reverse proxy.

## Запуск через venv и pip

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m deprecio.bot.main
```

После установки доступна команда `deprecio`.

### Автоматические ценовые алерты

`docker compose up -d` запускает отдельный процесс `alert-worker`, который
проверяет подписки с интервалом `PRICE_ALERT_CHECK_INTERVAL_SEC` (по умолчанию
3600 секунд). Для отправки сообщений ему нужен `DEPRECIO_BOT_TOKEN` из `.env`.
После временной ошибки worker пишет её в лог и продолжает работу со следующей
проверки.

Для постоянного запуска вне Docker:

```powershell
deprecio price-alert-worker
```

Для ручной однократной проверки можно оставить команду `check-alerts`;
`--dry-run` отключает отправку сообщений:

```powershell
deprecio check-alerts
deprecio check-alerts --dry-run
```

Лимит одной проверки настраивается через `DEPRECIO_ALERT_CHECK_TIMEOUT_SEC`
(по умолчанию 60 секунд).

### Сбор снимков истории цен

В PowerShell можно собрать снимок одной модели или пройти весь каталог:

```powershell
deprecio harvest-snapshot --model-id xiaomi-14 --source avito
deprecio harvest-all --source avito
deprecio harvest-all --dry-run
```

Снимки сохраняются в `.state/price_history.db` (или в `DEPRECIO_STATE_DIR`). Повторный запуск для той же модели,
источника и даты заменяет существующий снимок; `--dry-run` выполняет сбор без записи.

### Бесплатный импорт объявлений Avito

Если автоматический источник недоступен, соберите CSV с активными объявлениями и
импортируйте их локально. Шаблон колонок: [`data/templates/avito-listings.csv`](data/templates/avito-listings.csv).
Обязательны `model_id` (точный ID из каталога), `listing_id`, `title`, `price_rub`,
`url` и `condition`. Состояние указывается как `LIKE_NEW`, `EXCELLENT`, `GOOD`,
`DEFECTIVE` или `FOR_PARTS`; новые и неуточнённые лоты не принимаются. Ссылки
должны вести на `https://avito.ru`, а цена — быть фактической ценой объявления в рублях.

Сначала проверьте CSV без записи, затем выполните импорт:

```powershell
.venv/Scripts/python.exe -m deprecio.cli.main import-avito-csv .\offers.csv --dry-run
.venv/Scripts/python.exe -m deprecio.cli.main import-avito-csv .\offers.csv
```

Импорт заменяет текущий снимок у каждой модели, перечисленной в файле, чтобы старые
предложения не смешивались с новой выборкой. После импорта API сайта использует
эти цены без сетевого запроса. Если Telegram-бот уже запущен, перезапустите его,
чтобы сбросить кэш в памяти.

### Подержанные предложения магазинов

`deprecio harvest-used-offers` находит смартфоны через публичные sitemap Podlovi,
проверяет страницы уценки и выбирает только предложения с явным статусом
`UsedCondition`. Данные хранятся отдельно от статистики частных объявлений.
`used-offer-worker` повторяет сбор раз в сутки; Docker Compose запускает его
отдельным сервисом. Интервал задаётся через
`DEPRECIO_USED_OFFER_INTERVAL_SEC` (минимум один час).

Сбор уважает `robots.txt`, читает только объявленные sitemap и карточки товара без
поисковых параметров, не более двух карточек на модель за цикл. Охват ограничен
моделями, однозначно сопоставленными с каталогом Deprecio и найденными в sitemap.
На сайте откройте «Б/у в магазинах» и укажите бюджет. Кнопка модели ведёт
в её карточку, где можно посмотреть цены по конфигурациям и перейти к продавцу.
В Telegram тот же список доступен через кнопку «Смартфоны б/у» или команду
`/used 40000`. Витрина показывает предложения, замеченные за последние семь дней.

API: `GET /api/v1/analytics/used-offers?budget_rub=40000` возвращает модели,
отсортированные по минимальной цене, с числом предложений в пределах бюджета
и смещением следующей страницы. `GET /api/v1/analytics/devices/{model_id}/used-offers`
возвращает предложения для одной модели.

## Запуск через Docker

Создайте `.env` из `.env.example`. Для сайта запустите только API — токен Telegram не нужен:

```bash
docker compose up --build api
```

Откройте `http://localhost:8000/`. Чтобы запустить ещё Telegram-бота и фоновые сборщики,
укажите `DEPRECIO_BOT_TOKEN` и запустите нужные сервисы:

```bash
docker compose up --build api bot alert-worker used-offer-worker
```

`Dockerfile` собирает production-образ на Python 3.11. Compose хранит состояние и кэш в отдельных постоянных volumes.

## Единая локальная проверка

В PowerShell из корня репозитория выполните последовательность, совпадающую с CI:

```powershell
.venv/Scripts/python.exe -m pip install -e ".[dev]"
.venv/Scripts/python.exe -m pytest tests/ -v --cov=deprecio --cov-report=term-missing --cov-fail-under=70
.venv/Scripts/python.exe -m ruff check deprecio/
docker build --target runtime -t deprecio:local .
```

`make check` выполняет тесты с покрытием и Ruff, а `make docker-build` собирает runtime-образ. Makefile не содержит Unix-only команд и подходит для GNU Make в PowerShell.

## Синхронизация

### Репозитории (GitHub / GitVerse)

Для задачи создавайте короткую ветку с названием по проекту, например `feature/catalog-search` или `fix/market-cache`. Открывайте PR в GitHub и используйте **Squash and merge**. GitVerse обновляйте вручную после merge в GitHub:

```powershell
git switch main
git pull --ff-only origin main
git push gitverse main
```

### Избранное Telegram

При запуске бот создаёт `.state/favorites.db` (SQLite) с таблицей `favorites`: `user_id`, `model_id`, `created_at`; первичный ключ пары `user_id/model_id` предотвращает дубли. Данные принадлежат Telegram `user_id`, без отдельной авторизации. Команда `/favorites` и кнопка меню показывают максимум 10 записей на страницу с навигацией. FSM и тексты сообщений в это хранилище не записываются.

## Лицензия

MIT.
