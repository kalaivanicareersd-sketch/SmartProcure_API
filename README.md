# SmartProcure_API

FastAPI service that reads the grocery catalogue, platform prices and availability from PostgreSQL.

## Run

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # set PGPASSWORD and JWT_SECRET
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Interactive docs: http://localhost:8000/docs

## Endpoints

All `/api/v1` endpoints except login need an `Authorization: Bearer <token>` header.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/auth/login` | Sign in with an email that exists in `users` |
| GET | `/api/v1/auth/me` | Current user |
| GET | `/api/v1/platforms` | Active platforms with product counts |
| GET | `/api/v1/categories` | Categories with product counts |
| GET | `/api/v1/pincodes` | Delivery locations |
| GET | `/api/v1/products` | Product search with offers from each platform |
| GET | `/api/v1/products/{id}` | One product with all its offers |
| GET | `/api/v1/brands` | Brands with product counts |
| GET | `/api/v1/orders` | Signed-in user's orders |
| GET, POST | `/api/v1/addresses` | List or add delivery addresses |
| PUT | `/api/v1/addresses/{id}` | Edit an address or make it the default |
| GET, POST | `/api/v1/alerts` | List or create price alerts |
| PATCH | `/api/v1/alerts/{id}` | Pause or resume an alert |
| GET | `/health` | API and database check |

`/products` requires `pincode_id` and accepts `search`, `platform_id`, `category_id`, `brand_id` and
`product_id` (all repeatable), `min_price`, `max_price`, `in_stock`, `sort` (`name`, `price_asc`, `price_desc`, `savings`), `page` and `page_size`.

Email-only login does not prove who the user is. Add real authentication before exposing this publicly.

## Structure

- `app/routers`: HTTP endpoints
- `app/repositories`: SQL queries
- `app/core`: settings, connection pool, login tokens
- `app/schemas.py`: request and response models

## Test

Tests use the database configured in `.env` and only read from it.

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```
