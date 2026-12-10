const API = '/api/v1';

function $(id) { return document.getElementById(id); }

function money(value) {
  if (value == null) return 'Нет данных';
  return `${new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 }).format(value)} ₽`;
}

function number(value) {
  return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 }).format(value);
}

function editionName(type) {
  return ({ EAC_ROSTEST: 'РСТ / ЕАС', GLOBAL_EU: 'Глобальная (ЕС)', CN: 'Китайская', US: 'США', IN: 'Индия', OTHER: 'Другая' })[type] || type;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[char]));
}

async function api(path, options = {}) {
  const response = await fetch(API + path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const messages = {
      market_source_unavailable: 'Рыночный источник временно недоступен',
      not_found: 'Устройство не найдено',
      validation_error: 'Проверьте параметры запроса'
    };
    throw new Error(messages[body.code] || body.message || 'API недоступен');
  }
  return response.json();
}

function setMessage(text, error = false) {
  $('search-message').textContent = text;
  $('search-message').className = error ? 'message error' : 'message';
}

function replaceUrl(params) {
  const query = new URLSearchParams(params);
  history.pushState({}, '', query.toString() ? `/?${query}` : '/');
}

function selectedModelIds() {
  return [...document.querySelectorAll('.compare-check:checked')].map((input) => input.value);
}

function renderSearchCard(device) {
  return `<article class="result-card-wrap"><button class="result-card" data-id="${escapeHtml(device.model_id)}" aria-label="Открыть устройство ${escapeHtml(device.name)}"><p>${escapeHtml(device.brand)} · ${escapeHtml(device.lineage?.tier)}</p><h3>${escapeHtml(device.name)}</h3><p>${escapeHtml(device.chipset)}</p></button><label class="check-label"><input class="compare-check" type="checkbox" value="${escapeHtml(device.model_id)}" aria-label="Выбрать ${escapeHtml(device.name)} для сравнения"> Сравнить</label></article>`;
}

function bindSearchCards() {
  document.querySelectorAll('.result-card').forEach((card) => card.addEventListener('click', () => showDevice(card.dataset.id)));
  document.querySelectorAll('.compare-check').forEach((input) => input.addEventListener('change', updateCompareButton));
}

function updateCompareButton() {
  const count = selectedModelIds().length;
  $('compare-selected').disabled = count < 2 || count > 5;
  $('compare-selected').textContent = count > 5 ? 'Выбрано больше 5' : `Сравнить выбранные${count ? ` (${count})` : ''}`;
}

async function search(query, updateUrl = true) {
  if (updateUrl) replaceUrl({ q: query });
  $('results-title').textContent = 'Результаты поиска';
  $('results').innerHTML = '';
  setMessage('Загрузка...');
  $('result-count').textContent = '';
  try {
    const devices = await api(`/devices/search?query=${encodeURIComponent(query)}`);
    $('result-count').textContent = `${devices.length} найдено`;
    if (!devices.length) return setMessage('Ничего не найдено. Проверьте название модели.');
    setMessage('');
    $('results').innerHTML = devices.map(renderSearchCard).join('');
    bindSearchCards();
    updateCompareButton();
  } catch (error) { setMessage(error.message, true); }
}

async function loadFeatured() {
  $('results-title').textContent = 'Модели из каталога';
  $('results').innerHTML = '';
  setMessage('Загрузка каталога...');
  $('result-count').textContent = '';
  try {
    const devices = await api('/devices/featured');
    $('result-count').textContent = `${devices.length} моделей`;
    if (!devices.length) return setMessage('Каталог пока пуст.');
    setMessage('');
    $('results').innerHTML = devices.map(renderSearchCard).join('');
    bindSearchCards();
    updateCompareButton();
  } catch (error) { setMessage(error.message, true); }
}

async function compareModels(ids = selectedModelIds(), updateUrl = true) {
  const modelIds = ids.slice(0, 5);
  if (modelIds.length < 2) {
    $('compare-result').innerHTML = '<p class="message error">Выберите минимум две модели.</p>';
    return;
  }
  if (updateUrl) replaceUrl({ compare: modelIds.join(',') });
  $('compare-result').innerHTML = '<p class="message">Загрузка...</p>';
  try {
    const data = await api(`/analytics/compare?${modelIds.map((id) => `model_ids=${encodeURIComponent(id)}`).join('&')}`);
    $('compare-result').innerHTML = `<table class="comparison"><thead><tr><th>Модель</th><th>Цена</th><th>RV</th><th>Объявлений</th></tr></thead><tbody>${data.devices.map((device) => `<tr><td>${escapeHtml(device.name)}</td><td>${money(device.current_price_rub)}</td><td>${device.residual_value_percent == null ? '—' : `${device.residual_value_percent.toFixed(1)}%`}</td><td>${device.market_stats?.listings_count || 0}</td></tr>`).join('')}</tbody></table>`;
  } catch (error) { $('compare-result').innerHTML = `<p class="message error">${escapeHtml(error.message)}</p>`; }
}

function reportUrl(modelId, format) { return `${API}/reports/${encodeURIComponent(modelId)}?format=${encodeURIComponent(format)}`; }

function renderReportControls(modelId) {
  return `<div class="report-controls"><label for="report-format">Формат отчёта</label><select id="report-format" aria-label="Формат отчёта"><option>json</option><option>csv</option><option>md</option><option>html</option></select><a class="secondary report-link" href="${reportUrl(modelId, 'json')}" download aria-label="Скачать отчёт устройства">Скачать отчёт</a></div>`;
}

function renderUsedStoreOffers(data) {
  const offers = data.offers || [];
  if (data.error) return '<section class="panel"><h3>Подержанные предложения магазинов</h3><p class="muted">Не удалось загрузить предложения магазинов.</p></section>';
  if (!offers.length) return '<section class="panel"><h3>Подержанные предложения магазинов</h3><p class="muted">Свежих предложений с подтверждённым статусом б/у пока нет. Каталог обновляется фоновым сборщиком.</p></section>';
  const groups = new Map();
  offers.forEach((offer) => {
    const key = offer.memory_configuration || 'Память не указана';
    groups.set(key, [...(groups.get(key) || []), offer]);
  });
  const summaries = [...groups].map(([memory, items]) => {
    const prices = items.map((item) => item.price_rub).sort((a, b) => a - b);
    const middle = Math.floor(prices.length / 2);
    const median = prices.length % 2 ? prices[middle] : (prices[middle - 1] + prices[middle]) / 2;
    return `<tr><td>${escapeHtml(memory)}</td><td>${items.length}</td><td>${money(median)}</td><td>${money(prices[0])} – ${money(prices.at(-1))}</td></tr>`;
  }).join('');
  const rows = offers.map((offer) => `<tr><td>${escapeHtml(offer.merchant)}</td><td>${escapeHtml(offer.memory_configuration || 'Не указана')}</td><td>${escapeHtml(offer.condition)}</td><td>${money(offer.price_rub)}</td><td><a href="${escapeHtml(offer.seller_url)}" target="_blank" rel="noopener noreferrer">Магазин</a> · <a href="${escapeHtml(offer.product_url)}" target="_blank" rel="noopener noreferrer">Podlovi</a></td></tr>`).join('');
  const newest = offers.map((offer) => Date.parse(offer.observed_at)).filter(Number.isFinite).sort((a, b) => b - a)[0];
  const updated = newest ? new Intl.DateTimeFormat('ru-RU', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(newest)) : 'неизвестно';
  return `<section class="panel"><h3>Подержанные предложения магазинов</h3><p class="muted">Предложения со статусом б/у по данным Podlovi. Это отдельная выборка магазинных товаров, она не входит в статистику частного вторичного рынка. Обновлено: ${escapeHtml(updated)}.</p><h4>Сводка по конфигурациям</h4><div class="table-scroll"><table class="comparison"><thead><tr><th>Память</th><th>Магазинов</th><th>Медиана</th><th>Диапазон</th></tr></thead><tbody>${summaries}</tbody></table></div><h4>Предложения</h4><div class="table-scroll"><table class="comparison"><thead><tr><th>Магазин</th><th>Память</th><th>Состояние</th><th>Цена</th><th>Ссылки</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
}

function renderDevice(device, history, usedOffers, marketResponse) {
  const market = marketResponse?.market_stats;
  const hasMarket = Boolean(market?.listings_count);
  const msrp = device.editions?.flatMap((edition) => edition.memory_variants || [])
    .find((variant) => variant.currency === 'RUB')?.msrp_local;
  const points = (history.chart || []).map((point) => point.price_rub).filter(Number.isFinite);
  const max = Math.max(...points, 1);
  const min = Math.min(...points, max);
  const poly = points.map((value, index) => `${index * (100 / Math.max(points.length - 1, 1))},${170 - ((value - min) / Math.max(max - min, 1)) * 150}`).join(' ');
  $('device-title').textContent = device.name;
  const qualityNote = device.estimated_fields?.length ? '<p class="message">Часть характеристик и MSRP оценочные, а не подтверждённые источником.</p>' : '';
  const observedAt = market?.updated_at
    ? new Intl.DateTimeFormat('ru-RU', { dateStyle: 'medium' }).format(new Date(`${market.updated_at}T00:00:00`))
    : null;
  const marketNote = hasMarket
    ? `<p class="message">Цены активных объявлений Avito, не завершённых сделок. ${market.memory_configuration ? `Основная конфигурация: ${escapeHtml(market.memory_configuration)}. ` : ''}Обновлено: ${escapeHtml(observedAt || 'дата неизвестна')}.</p>`
    : `<p class="message ${marketResponse?.error ? 'error' : ''}">${marketResponse?.error
      ? `Рыночный источник сейчас недоступен: ${escapeHtml(marketResponse.error)}. Цены не подменяем.`
      : 'Свежие объявления для этой модели не найдены. Стартовая цена устройства не является ценой вторичного рынка.'} <a href="/api/v1/market/import-template" download>Скачать CSV-шаблон, чтобы добавить проверенные объявления</a>.</p>`;
  const editions = (device.editions || []).flatMap((edition) => (edition.memory_variants || []).map((variant) => `<tr><td>${escapeHtml(editionName(edition.edition_type))}</td><td>${variant.ram_gb} / ${variant.storage_gb} ГБ</td><td>${number(variant.msrp_local)} ${escapeHtml(variant.currency)}</td><td>${edition.hardware?.has_nfc ? 'NFC' : 'Без NFC'} · ${escapeHtml(edition.hardware?.sim_slots || 'SIM не указаны')}</td></tr>`));

  $('device-content').innerHTML = `${qualityNote}${marketNote}<div class="device-header"><div><h3>${escapeHtml(device.name)}</h3><span class="muted">${escapeHtml(device.brand)} · ${escapeHtml(device.lineage?.tier)} · ${escapeHtml(device.chipset)}</span></div><span class="muted">${escapeHtml(device.model_id)}</span></div><div class="metrics"><div class="metric"><small>Медиана объявлений</small><strong>${money(market?.median_price_rub)}</strong></div><div class="metric"><small>Диапазон цен</small><strong>${hasMarket ? `${money(market.min_price_rub)} – ${money(market.max_price_rub)}` : '—'}</strong></div><div class="metric"><small>Объявлений</small><strong>${hasMarket ? number(market.listings_count) : '—'}</strong></div><div class="metric"><small>Стартовая цена</small><strong>${money(msrp)}</strong></div></div>${renderUsedStoreOffers(usedOffers)}<div class="panel-grid"><div class="panel"><h3>История цен</h3>${points.length ? `<svg class="chart" viewBox="0 0 100 180" preserveAspectRatio="none" role="img" aria-label="График истории цен"><line x1="0" y1="170" x2="100" y2="170"/><polyline points="${poly}"/></svg><p class="muted">Изменение: ${history.price_change_percent == null ? 'нет данных' : `${history.price_change_percent}%`}</p>` : '<p class="muted">История цен пока отсутствует.</p>'}</div><div class="panel"><h3>Прогноз</h3><p class="muted">Оценочный сценарий по профилю бренда, не прогноз обученной модели.</p><p class="muted">${hasMarket ? 'Прогноз рассчитан по текущей медиане объявлений.' : 'Для прогноза нужна выборка цен вторичного рынка.'}</p></div></div>${editions.length ? `<div class="panel"><h3>Версии и комплектации</h3><div class="table-scroll"><table class="comparison"><thead><tr><th>Версия</th><th>Память</th><th>Стартовая цена</th><th>Особенности</th></tr></thead><tbody>${editions.join('')}</tbody></table></div></div>` : ''}${renderReportControls(device.model_id)}`;
  $('report-format').addEventListener('change', (event) => { $('device-content').querySelector('.report-link').href = reportUrl(device.model_id, event.target.value); });
}

async function showDevice(id, updateUrl = true) {
  if (updateUrl) replaceUrl({ device: id });
  $('device-section').hidden = false;
  $('device-content').innerHTML = '<div class="message">Загрузка аналитики...</div>';
  $('device-error').hidden = true;
  try {
    const [device, history, usedOffers, market] = await Promise.all([
      api(`/devices/${encodeURIComponent(id)}`),
      api(`/devices/${encodeURIComponent(id)}/price-history?limit=12`).catch(() => ({ chart: [] })),
      api(`/analytics/devices/${encodeURIComponent(id)}/used-offers`).catch(() => ({ error: true })),
      api(`/analytics/devices/${encodeURIComponent(id)}/market`).catch((error) => ({ error: error.message }))
    ]);
    renderDevice(device, history, usedOffers, market);
    $('device-section').scrollIntoView();
  } catch (error) {
    $('device-error').textContent = error.message;
    $('device-error').hidden = false;
    $('device-content').innerHTML = '';
  }
}

let usedBudget = '';
let usedOffset = null;
let usedRequest;

async function loadUsedOffers(offset = 0) {
  usedRequest?.abort();
  const request = new AbortController();
  usedRequest = request;
  const params = new URLSearchParams({ offset });
  if (usedBudget) params.set('budget_rub', usedBudget);
  const results = $('used-results');
  if (!offset) {
    results.replaceChildren();
    $('used-more').hidden = true;
  }
  $('used-more').disabled = true;
  $('used-status').textContent = 'Загрузка предложений…';
  try {
    const data = await api(`/analytics/used-offers?${params}`, { signal: request.signal });
    if (request.signal.aborted) return;
    for (const offer of data.results) {
      const card = document.createElement('article');
      card.className = 'result-card-wrap';
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'result-card';
      button.innerHTML = `<h3>${escapeHtml(offer.product_name)}</h3><strong>от ${money(offer.min_price_rub)}</strong><p>Предложений: ${number(offer.offers_count)}</p>`;
      button.addEventListener('click', () => showDevice(offer.model_id));
      card.append(button);
      results.append(card);
    }
    usedOffset = data.next_offset;
    $('used-more').hidden = usedOffset == null;
    $('used-status').textContent = results.children.length
      ? `Показано моделей: ${number(results.children.length)}`
      : 'Свежих предложений по этим условиям пока нет.';
  } catch (error) {
    if (!request.signal.aborted) $('used-status').textContent = error.message;
  } finally {
    if (request === usedRequest) $('used-more').disabled = false;
  }
}

function recommendationPayload() {
  const form = new FormData($('recommendation-form'));
  const payload = { limit: 20 };
  ['budget_min_rub', 'budget_max_rub'].forEach((field) => { if (form.get(field)) payload[field] = Number(form.get(field)); });
  ['tier', 'brand'].forEach((field) => { if (form.get(field)) payload[field] = form.get(field); });
  return payload;
}

async function recommend(updateUrl = true) {
  const payload = recommendationPayload();
  if (updateUrl) replaceUrl({ recommendations: '1', ...payload });
  $('recommendation-result').innerHTML = '<p class="message">Загрузка...</p>';
  try {
    const data = await api('/recommendations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
    const rows = data.results.map((item) => `<tr><td>${escapeHtml(item.device.name)}</td><td>${money(item.price_rub)}</td><td>${item.device.residual_value_percent == null ? '—' : `${item.device.residual_value_percent.toFixed(1)}%`}</td><td>${item.score.toFixed(2)}</td></tr>`).join('');
    const noMarket = data.insufficient_data?.length
      ? `<p class="message">Для ${data.insufficient_data.length} моделей нет проверенных цен б/у; они исключены из подбора.</p>`
      : '';
    $('recommendation-result').innerHTML = `${rows ? `<table class="comparison"><thead><tr><th>Имя</th><th>Цена б/у</th><th>RV</th><th>Score</th></tr></thead><tbody>${rows}</tbody></table>` : '<p class="message">Подходящих устройств с проверенной ценой б/у не найдено.</p>'}${noMarket}`;
  } catch (error) { $('recommendation-result').innerHTML = `<p class="message error">${escapeHtml(error.message)}</p>`; }
}

async function init() {
  try { await api('/devices/search?query=xiaomi'); $('api-status').textContent = 'API: онлайн'; $('api-status').classList.add('online'); }
  catch { $('api-status').textContent = 'API: ошибка'; }
  const params = new URLSearchParams(location.search);
  if (params.get('device')) await showDevice(params.get('device'), false);
  else if (params.get('q')) { $('search-input').value = params.get('q'); await search(params.get('q'), false); }
  else await loadFeatured();
  if (params.get('compare')) await compareModels(params.get('compare').split(','), false);
  if (params.get('recommendations')) {
    ['budget_min_rub', 'budget_max_rub', 'tier', 'brand'].forEach((field) => { if (params.has(field)) $(field).value = params.get(field); });
    await recommend(false);
  }
}

$('search-form').addEventListener('submit', (event) => { event.preventDefault(); search($('search-input').value.trim()); });
$('used-form').addEventListener('submit', (event) => {
  event.preventDefault();
  usedBudget = $('used-budget').value;
  loadUsedOffers();
});
$('used-more').addEventListener('click', () => {
  if (usedOffset != null) loadUsedOffers(usedOffset);
});
$('recommendation-form').addEventListener('submit', (event) => { event.preventDefault(); recommend(); });
$('compare-selected').addEventListener('click', () => compareModels());
$('share-button').addEventListener('click', async () => { await navigator.clipboard?.writeText(location.href); $('share-button').textContent = 'Ссылка скопирована'; });
window.addEventListener('popstate', init);
init();
loadUsedOffers();
