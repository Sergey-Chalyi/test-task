# Price Tracker

API service that tracks the price dynamics of products across multiple stores,
shows today's price range and a rising/falling/unchanged trend, renders every
amount in a user-selected currency, and emails users when a product drops below
a target price.

Stack: **Django 5 + DRF**, **PostgreSQL**, **Celery + Redis**. Currency data
comes from the **National Bank of Ukraine (NBU)** open API.

> This repository is a solution to the task in [`source-task.md`](source-task.md).
> The registration/login flow itself is intentionally out of scope (per the
> task); the rest — data model, ingestion, aggregation, currency conversion,
> alerts and the read API — is implemented and tested.

---

## Table of contents

- [Quick start (Docker)](#quick-start-docker)
- [Local development](#local-development)
- [Architecture](#architecture)
- [Data model](#data-model)
- [API](#api)
- [Currency handling](#currency-handling)
- [Trend detection](#trend-detection)
- [Background jobs](#background-jobs)
- [Designing for scale](#designing-for-scale)
- [Testing](#testing)
- [Assumptions](#assumptions-questions-left-for-clarification)
- [Requirement → implementation map](#requirement--implementation-map)
- [Possible improvements](#possible-improvements)

---

## Quick start (Docker)

```bash
cp .env.example .env
docker compose up --build            # starts db, redis, web, worker, beat

# in another shell — create schema is automatic; load demo data:
docker compose exec web python manage.py seed_demo
docker compose exec web python manage.py createsuperuser
```

Then open:

- Swagger UI: <http://localhost:8000/api/docs/>
- Admin: <http://localhost:8000/admin/>
- Browsable API (log in via `/api-auth/login/`): <http://localhost:8000/api/products/>

`seed_demo` creates a demo user **`demo@example.com` / `demo12345`** with a full
watchlist, price history and one alert, so every endpoint returns data
immediately.

## Local development

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# Point POSTGRES_* in .env at a local Postgres, then:
python manage.py migrate
python manage.py seed_demo --offline     # synthesize data without hitting external APIs
python manage.py runserver

# Or pull real data synchronously (no broker needed):
python manage.py refresh_currency_rates --days 30   # NBU rates
python manage.py refresh_prices                     # store prices (needs offers to exist)
python manage.py rebuild_stats                      # daily aggregates
```

Run the test suite (uses SQLite + eager Celery, no services needed):

```bash
pytest
```

---

## Architecture

```
              ┌──────────────┐        ┌────────────────────┐
 dummyjson ──▶│ StoreAdapter │        │  NBU exchange API   │
 fakestore ──▶│  (per store) │        └─────────┬──────────┘
              └──────┬───────┘                  │
                     │ normalized prices        │ UAH rates
                     ▼                           ▼
   Celery beat ─▶ ingest_store_prices     refresh_currency_rates
                     │                           │
                     ▼                           ▼
              PriceRecord (USD, daily)     CurrencyRate (per day)
                     │
                     ▼
             rebuild_daily_stats  ──▶  ProductDailyStat (min/max/avg + trend)
                     │                           │
                     ▼                           │  factor applied at read time
             evaluate_price_alerts               ▼
                     │                    DRF API  ── ?currency=UAH ──▶ client
                     ▼
                 email (SMTP)
```

The code is split into four Django apps, each with a clear responsibility:

| App          | Responsibility |
|--------------|----------------|
| `accounts`   | Custom email-based `User`. |
| `currencies` | Currency reference data, NBU client, USD↔currency conversion. |
| `catalog`    | Stores, products, offers, price history, daily aggregates, the read API, ingestion & aggregation services + Celery tasks. |
| `alerts`     | Price-drop alerts (model, API, evaluation task, email). |

Business logic lives in **services** (`services/…`) and **selectors**
(read queries), keeping views thin and logic unit-testable without HTTP.

---

## Data model

```
User ──< WatchlistItem >── Product ──< ProductOffer >── Store
                              │             │
                              │             └──< PriceRecord (date, price USD)
                              │
                              ├──< ProductDailyStat (date, min/max/avg, trend)
                              └──< PriceAlert (threshold, currency)

Currency ──< CurrencyRate (date, rate_to_uah)
```

Key entities and why they exist:

- **`Store`** — an external shop. `adapter_key` selects the integration class,
  so adding a store is “write an adapter + insert a row”, never a change to the
  fetch pipeline (*"list of stores can expand"*).
- **`Product`** — a logical product tracked across stores.
- **`ProductOffer`** — a product’s listing in one store (`store`, `external_id`).
  A product may live in some or all stores; each store lists it at most once.
  This is where ids from different APIs are combined arbitrarily.
- **`PriceRecord`** — one price per offer per day, stored in **USD** (the base
  currency). This is the high-volume table; see [scale](#designing-for-scale).
  History periods differ naturally per store because each offer has its own rows.
- **`ProductDailyStat`** — a **pre-computed** per-product/day aggregate
  (min/max/avg + trend) that powers the list page in one indexed query.
- **`Currency` / `CurrencyRate`** — display currencies and their daily value in
  UAH (the NBU’s native quote base).
- **`WatchlistItem`** — the user’s tracked-product list.
- **`PriceAlert`** — “email me when this product drops below X {currency}”.

---

## API

All endpoints require authentication and are under `/api/`. Money-returning
endpoints accept `?currency=<ISO code>` (default `USD`) and return amounts as
strings (to avoid float rounding).

| Method | Path | Purpose | Task page |
|--------|------|---------|-----------|
| `GET`  | `/api/products/` | List watched products: name, today’s price range, trend. `?ordering=price|-price|trend|-trend|name` | 5.1 |
| `GET`  | `/api/products/{id}/` | Product page: name, description, price range | 5.2 |
| `GET`  | `/api/products/{id}/prices/` | “Show all prices”: today’s store→price pairs | 5.2 |
| `GET`  | `/api/products/{id}/history/` | “Show price history”: per-store series + average line (`?from=&to=`) | 5.2 |
| `GET`/`POST`/`DELETE` | `/api/watchlist/` | Manage tracked products | 2 |
| `GET`/`POST`/`PATCH`/`DELETE` | `/api/alerts/` | Manage price-drop alerts | 5.2 |
| `GET`  | `/api/stores/`, `/api/currencies/` | Reference data | — |

Example — product list in hryvnia, most-expensive first:

```bash
curl -u demo@example.com:demo12345 \
  "http://localhost:8000/api/products/?currency=UAH&ordering=-price"
```

```json
{
  "count": 15,
  "results": [
    {"id": 7, "name": "…", "currency": "UAH", "date": "2026-07-10",
     "price_min": "4210.50", "price_max": "5330.00",
     "trend": "down", "store_count": 2}
  ]
}
```

The full contract is browsable at `/api/docs/` (generated from the code via
drf-spectacular).

---

## Currency handling

- Prices are stored once, in **USD**.
- The **NBU** API quotes every currency against **UAH**, so each rate is stored
  as `rate_to_uah`. Any conversion is a UAH cross-rate:

  ```
  amount_to = amount_from · rate_to_uah(from) / rate_to_uah(to)
  ```

  (`rate_to_uah("UAH") = 1` by definition). This supports UAH, USD, EUR and any
  other NBU currency uniformly.
- **Single-date reads** (list/detail/prices) compute the factor **once** and
  reuse it for the whole page. **History** uses a `RateProvider` that preloads
  the date range and applies each day’s rate (with a weekend/holiday fallback to
  the last published day).
- Missing rate ⇒ a clear `400` rather than a wrong number.

## Trend detection

The list page shows rising / falling / unchanged **vs. the average price over
the previous 30 days** (`TREND_WINDOW_DAYS`). Implementation
(`services/pricing.classify_trend`):

- *baseline* = mean of all price records across the product’s stores in the
  trailing 30-day window;
- compare **today’s average price** to the baseline;
- within `±TREND_FLAT_THRESHOLD` (default 1%) ⇒ `same`, else `up`/`down`;
- no history ⇒ `unknown`.

## Background jobs

Registered in `CELERY_BEAT_SCHEDULE` (run by the `beat` container; each is also
callable manually):

| Task | What it does |
|------|--------------|
| `currencies.refresh_currency_rates` | Pull NBU rates (idempotent upsert; `days_back=N` to backfill). |
| `catalog.refresh_all_store_prices` | Fan out one `refresh_store_prices` task per active store. |
| `catalog.rebuild_daily_stats` | Recompute `ProductDailyStat` for the day. |
| `alerts.evaluate_price_alerts` | Email users whose product fell below their threshold. |

Alerts fire **once per downward crossing**: an alert is “armed” only while the
price is above the threshold, fires and disarms on the drop, and re-arms when
the price recovers — so users aren’t emailed every run while a price stays low.

Each job is also exposed as a **management command** for manual/synchronous use
without a broker: `refresh_currency_rates`, `refresh_prices`, `rebuild_stats`.

---

## Designing for scale

The task calls out *millions of products* and *years of daily history*. The
design keeps the hot path cheap:

1. **The list page never aggregates raw history at request time.** It reads
   `ProductDailyStat` — one row per product per day — which is indexed on
   `(date, price_min)`, `(date, price_max)`, `(date, trend)` for sorting and
   pagination.
2. **Currency conversion doesn’t break DB sorting.** On a given day the
   USD→currency factor is constant, so ordering by the stored USD columns equals
   ordering by the converted amount. Only the current page is converted.
3. **`PriceRecord` is indexed for its two access patterns** — `(offer, -date)`
   for a product’s history, `(date)` for the daily rollup — and is a natural
   candidate for **PostgreSQL range partitioning by `date`** (old partitions can
   be detached/archived cheaply).
4. **Aggregation is set-based.** `rebuild_daily_stats` uses two `GROUP BY`
   queries + one bulk upsert rather than a query per product, and can be sharded
   by product-id range and fanned out across Celery workers.
5. **Ingestion is one API call per store** + a bulk upsert, and each store runs
   as an isolated task so one slow store can’t block the rest.

---

## Testing

```bash
pytest            # 27 tests
ruff check .      # lint
```

Coverage highlights: currency cross-rates & weekend fallback, trend
classification, daily-stat aggregation, adapter normalization (HTTP mocked with
`responses`), the full read API (list/detail/prices/history, currency
conversion, auth), alert firing/re-arming, and an end-to-end `seed_demo` run.
Tests use SQLite in-memory and eager Celery, so no external services are needed.

---

## Assumptions (questions “left for clarification”)

- Base/source price currency is **USD**; display currency is user-selected.
- **NBU** was chosen for Ukrainian FX (official, key-less, has historical rates).
- The “product list” page is the **authenticated user’s watchlist** (that is the
  “list of products they track” from the task).
- **Trend** compares today’s *average* price to the trailing-30-day average;
  “same” uses a ±1% band (both configurable via env).
- **Alert threshold** is specified in a currency and compared against the
  product’s **lowest** current price (`price_min`).
- Creating products/offers is out of scope as a user flow; `seed_demo` (and the
  admin) stand in for it, combining ids from both APIs arbitrarily as allowed.

## Requirement → implementation map

| Task item | Where |
|-----------|-------|
| email+password user | `apps/accounts/models.py` |
| user’s product list | `WatchlistItem`, `/api/watchlist/` |
| dummyjson + fakestore integration | `apps/catalog/services/adapters.py` |
| UA currency rates (current + historical) | `apps/currencies/` (NBU client + `CurrencyRate`) |
| choose display currency | `?currency=` on every price endpoint |
| list: name, today range, trend, sorting | `ProductViewSet.list`, `ProductDailyStat` |
| product page: name/description/range | `ProductViewSet.retrieve` |
| “show all prices” | `ProductViewSet.prices` |
| “show price history” (per-store + average) | `ProductViewSet.history`, `selectors.price_history` |
| price-drop email alert | `apps/alerts/` |

## Possible improvements

- JWT/registration endpoints (deliberately omitted per the task).
- Cache NBU responses and the per-day conversion factor (Redis).
- Range-partition `PriceRecord` and add a materialized/rolled-up monthly history
  for very long ranges.
- Down-sample history responses (e.g. weekly buckets) for multi-year windows.
- Idempotency keys / retries hardening on external calls; per-store rate limits.
