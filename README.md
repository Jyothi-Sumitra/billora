# Billora

GST invoice generation for small businesses. Billora is split into a FastAPI/PostgreSQL API and a React/Vite client. It supports multi-business isolation, a product/customer catalogue, immutable issued-invoice snapshots, Decimal GST calculations, and backend ReportLab PDFs.

## Architecture

- **API:** FastAPI, SQLAlchemy 2, Pydantic, JWT/password authentication.
- **Data:** PostgreSQL in production; `DATABASE_URL` can point to SQLite for local development/tests. Every tenant-owned query is restricted to the authenticated business.
- **Issuing:** an invoice is created as a draft. Issuing runs in a transaction, locks the business settings row, allocates the next unique number, snapshots business/customer/item data, and persists tax totals.
- **GST:** Decimal-only calculations. Matching business/customer state codes uses CGST+SGST; otherwise IGST.
- **PDF:** backend-only ReportLab A4 renderer, with configurable business data. It is intentionally isolated in `app/pdf/invoice.py` for template refinement.

## Setup

1. Copy `.env.example` to `backend/.env` (or set these variables in your shell) and set `DATABASE_URL` and `SECRET_KEY`.
2. Create a PostgreSQL database and run `alembic upgrade head` from `backend` after configuring migrations.
3. `cd backend; python -m venv .venv; .venv\\Scripts\\pip install -r requirements.txt; .venv\\Scripts\\uvicorn app.main:app --reload`
4. `cd frontend; npm install; npm run dev`

The API is served at `http://localhost:8000`, with API docs at `/docs`; the client defaults to `http://localhost:5173`.

## Tests

`cd backend; pytest`

`cd frontend; npm run build`

## Environment

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL SQLAlchemy URL |
| `SECRET_KEY` | JWT signing secret (required outside development) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Token lifetime |
| `CORS_ORIGINS` | Comma-separated trusted frontend origins |

## PDF reference

Place the source document at `reference/Invoice.pdf`. It was not included in the initial repository, so the current layout is a configurable professional GST layout and needs a final visual calibration pass once that file is supplied.
