# PharmStock

![CI](https://github.com/Khatchi/pharmstock-inventory-system/actions/workflows/ci.yml/badge.svg)

A pharmacy inventory management API for tracking medications, batch expirations, stock movements, alerts, suppliers, and reports.

## Overview

PharmStock is a backend REST API built for an **in-house pharmacy team** (administrators, managers, pharmacists, and staff). It prevents negative or inconsistent stock, enforces batch-level expiry and recall rules, maintains an append-only audit trail of every stock movement, and restricts operations by user role. It is built with production practices in mind.

### Tech Stack

| Component | Package / Technology | Pinned Version |
|---|---|---|
| Web Framework | Django | `5.2.20` |
| REST API | djangorestframework | `3.18.3` |
| Database | PostgreSQL (`psycopg2-binary`) | `2.9.10` |
| Authentication | djangorestframework_simplejwt | `5.5.1` |
| API Documentation | drf-spectacular | `0.30.0` |
| Filtering | django-filter | `25.1` |
| CORS | django-cors-headers | `4.9.0` |
| Environment Config | django-environ | `0.12.0` |
| Image Handling | pillow | `13.0.0` |
| WSGI Server | gunicorn | `27.0.1` |
| Static Files | whitenoise | `6.12.0` |

## Features

- **Medications and Categories:** Hierarchical drug categories with cycle prevention and automatic level cascading, plus medication catalog management (`drug_code`, dosage form, strength, prescription/controlled flags).
- **Inventory Items and Batches:** Stock tracking per medication with reorder thresholds, shelf locations, batch/lot tracking, manufacture/expiry date validation, and an `update_expired_batches` management command.
- **Append-Only Stock Transactions:** `IN`, `OUT`, `ADJUST`, `TRANSFER`, `RETURN`, `EXPIRED`, and `DAMAGED` movements recorded with `created_by` and `created_at`; historical transactions cannot be edited or deleted through the API.
- **Stock Transfers and Physical Counts:** Inter-location transfer workflow (`PENDING`/`IN_TRANSIT` to `COMPLETED`) and physical cycle-count reconciliation that logs `ADJUST` transactions on discrepancies.
- **Automated Stock Alerts:** Automatic creation, deduplication, and auto-resolution of `LOW_STOCK`, `OUT_OF_STOCK`, and `EXPIRING_SOON` (within 90 days) alerts inside stock-changing transactions.
- **Suppliers:** Supplier directory with type, contact details, active status, search, and filtering.
- **Synchronous CSV Reports:** On-demand CSV generation for `INVENTORY_LEVEL`, `LOW_STOCK`, `EXPIRATION`, and `TRANSACTION_HISTORY`, with `PENDING -> PROCESSING -> COMPLETED/FAILED` status tracking and role-scoped downloads.
- **Role-Based Access Control and Account Management:** Email-based authentication, rotating/blacklisted JWT refresh tokens, logout revocation, self-service `/me/` and password change, and admin-controlled user lifecycle (`deactivate`, `reactivate`, protected delete).

## Architecture

### Repository Structure

```text
pharmstock-inventory-system/
├── backend/
│   ├── pharmstock/               # Project settings, root URLs, WSGI/ASGI, /health/
│   ├── apps/
│   │   ├── authentication/       # Custom User (UUID PK, email login), UserProfile, JWT & account endpoints
│   │   ├── inventory/            # Categories, medications, items, batches, transactions, alerts, transfers, counts
│   │   │   ├── management/commands/update_expired_batches.py
│   │   │   └── services.py       # Atomic stock, transfer, count, and alert service layer
│   │   ├── reports/              # Report model, synchronous CSV generator (services.py), download endpoint
│   │   └── suppliers/            # Supplier catalog and API
│   ├── utils/
│   │   └── permissions.py        # Role-based DRF permission classes
│   ├── manage.py
│   ├── requirements.txt
│   └── .env.example
├── docs/
│   └── REVIEW_STATUS.md          # Tracking of codebase review findings
├── frontend/                     # Vite + React + TypeScript scaffold (empty placeholders; planned)
└── README.md
```

### Request Flow

```text
urls.py -> DRF ViewSet / APIView (permissions & throttling) -> Serializer (input validation)
        -> Service Layer (transaction.atomic + business rules) -> Django ORM -> PostgreSQL
```

### Service Layer (`apps/inventory/services.py` and `apps/reports/services.py`)

- **`apps/inventory/services.py`:** Centralizes all stock mutations in `record_transaction()`, `complete_transfer()`, and `reconcile_count()`. Every operation locks the target `InventoryItem` and `BatchInfo` rows with `select_for_update()` inside `transaction.atomic()`, validates quantities, expiry, and recall status, updates stock using `F()` expressions, creates the `StockTransaction`, and calls `_sync_stock_alerts()`.
- **`apps/reports/services.py`:** Implements `generate_report()` synchronously during report creation, streaming CSV output into `MEDIA_ROOT/reports/` via Django's `FileField` storage and transitioning status to `COMPLETED` or `FAILED` with a safe error message.

## Engineering Highlights

- **Atomic Concurrency Control:** `transaction.atomic()`, `select_for_update()`, and `F()` expressions on all stock-changing paths prevent lost updates and negative stock.
- **Database Integrity:** 15 PostgreSQL `CheckConstraint`s across `InventoryItem`, `BatchInfo`, `StockTransaction`, `StockTransfer`, and `InventoryCount` enforce non-negative stock, positive transaction/transfer quantities, threshold ordering (`minimum_threshold <= reorder_point <= maximum_capacity`), `current_quantity <= received_quantity`, and `expiry_date > manufacture_date`.
- **Locked-Down API Surface:** `InventoryItem.current_stock`, `InventoryItem.last_counted`, `BatchInfo.current_quantity`, `StockTransfer.status`, `InventoryCount.expected_quantity`/`status`, and `Report.status` are read-only; starting stock enters only via `IN` transactions; `StockTransactionViewSet` is append-only (`POST`/`GET` only).
- **JWT Security:** 30-minute access tokens, 12-hour refresh tokens with `ROTATE_REFRESH_TOKENS=True` and `BLACKLIST_AFTER_ROTATION=True`, inactive-user rejection on refresh, and `POST /api/v1/auth/logout/` token blacklisting.
- **Throttling and Password Validation:** `AnonRateThrottle` (`60/hour`), `UserRateThrottle` (`1000/hour`), `ScopedRateThrottle` (`10/minute` on `token/`, `token/refresh/`, `logout/`), and `AUTH_PASSWORD_VALIDATORS` enforced in `UserSerializer` and `PasswordChangeSerializer`.
- **Operations & Security Configuration:** `/health/` database connectivity probe (`200`/`503`), structured console `LOGGING` (`django` and `apps`), `WhiteNoise` static file serving, `gunicorn`, and environment-flagged HTTPS/HSTS/secure-cookie/proxy settings that default to safe values when `DEBUG=False`.

## Roles and Permissions

Permissions are enforced via `User.role` in `backend/utils/permissions.py` (not `is_staff`):

| Capability | `ADMIN` | `MANAGER` | `PHARMACIST` | `STAFF` |
|---|---|---|---|---|
| Manage users (`users/`, `deactivate`, `reactivate`) | Yes | No | No | No |
| View / update own `UserProfile` & `/me/` | Yes (any profile) | Own only | Own only | Own only |
| Read categories, medications, inventory, batches, suppliers | Yes | Yes | Yes | Yes |
| Create / update categories, medications, inventory items, suppliers | Yes | Yes | No | No |
| Create / update batches, transactions, counts, transfers; resolve alerts | Yes | Yes | Yes | No |
| Delete any inventory or supplier record | Yes | No | No | No |
| List / retrieve / download reports | All | All | Own only | Own only |

## API Overview

All API endpoints are versioned under `/api/v1/`.

### System & Documentation

| Method | Path | Access | Notes |
|---|---|---|---|
| `GET` | `/health/` | Public (`AllowAny`) | Checks DB (`SELECT 1`), returns `200` or `503` |
| `GET` | `/admin/` | Django Staff | Django Admin (`current_stock` / `current_quantity` read-only) |
| `GET` | `/api/schema/`, `/swagger/`, `/redoc/` | Public if `DEBUG=True`, `ADMIN` only if `DEBUG=False` | OpenAPI 3 schema, Swagger UI & ReDoc |

### Authentication (`/api/v1/auth/`)

Self-registration and email-based password reset are intentionally omitted; user accounts are provisioned and reset by `ADMIN` users for in-house control.

| Method | Path | Access | Notes |
|---|---|---|---|
| `POST` | `/api/v1/auth/token/` | Public (`auth` throttle) | Issues JWT `access`, `refresh`, and `user` |
| `POST` | `/api/v1/auth/token/refresh/` | Public (`auth` throttle) | Rotates refresh token; rejects inactive/blacklisted |
| `POST` | `/api/v1/auth/logout/` | Authenticated (`auth` throttle) | Blacklists refresh token (`205`) |
| `GET`, `PATCH` | `/api/v1/auth/me/` | Authenticated | View/update `first_name`, `last_name`, and nested `profile` |
| `POST` | `/api/v1/auth/password/change/` | Authenticated | Verifies `old_password`, validates `new_password`, blacklists old tokens |
| `GET`, `POST`, `PATCH`, `DELETE` | `/api/v1/auth/users/` | `ADMIN` | Full CRUD; `DELETE` returns `409` if audit history exists; blocks self/last-admin delete |
| `POST` | `/api/v1/auth/users/<id>/deactivate/`, `reactivate/` | `ADMIN` | Toggles `is_active` and revokes tokens; blocks self/last-admin deactivation |
| `GET`, `PATCH` | `/api/v1/auth/profiles/` | Owner or `ADMIN` | `POST` and `DELETE` disabled (`405`) |

### Inventory, Suppliers & Reports

| App | Base Path | Supported Operations |
|---|---|---|
| `inventory` | `/api/v1/inventory/categories/` | CRUD (`IsAdminOrManagerWrite`) |
| `inventory` | `/api/v1/inventory/medications/` | CRUD (`IsAdminOrManagerWrite`) |
| `inventory` | `/api/v1/inventory/inventory-items/` | CRUD (`IsAdminOrManagerWrite`; `current_stock` read-only) |
| `inventory` | `/api/v1/inventory/batches/` | CRUD (`IsPharmacyStaffWrite`; `current_quantity` read-only, starts at `0`) |
| `inventory` | `/api/v1/inventory/transactions/` | `GET`, `POST` only (`IsPharmacyStaffWrite`; append-only) |
| `inventory` | `/api/v1/inventory/alerts/` & `.../resolve/` | CRUD + `POST resolve/` (`IsPharmacyStaffWrite`) |
| `inventory` | `/api/v1/inventory/transfers/` & `.../complete/` | CRUD + `POST complete/` (`IsPharmacyStaffWrite`; `status` read-only) |
| `inventory` | `/api/v1/inventory/counts/` | CRUD (`IsPharmacyStaffWrite`; reconciles discrepancies) |
| `suppliers` | `/api/v1/suppliers/` | CRUD (`IsAdminOrManagerWrite`) |
| `reports` | `/api/v1/reports/` & `.../<id>/download/` | `GET`, `POST`, `download` (`IsAuthenticated`, role-scoped queryset) |

## Getting Started (Linux / WSL)

### 1. Prerequisites

- Python 3.10+ (tested on Python 3.12)
- PostgreSQL 15+
- Git

### 2. Install PostgreSQL and Create the Database

```bash
sudo apt update && sudo apt install -y postgresql postgresql-contrib
sudo service postgresql start

sudo -u postgres psql -c "CREATE USER pharmstock_user WITH PASSWORD 'replace-with-db-password';"
sudo -u postgres psql -c "CREATE DATABASE pharmstock_db OWNER pharmstock_user;"
# Required only if running Django's test suite against PostgreSQL:
sudo -u postgres psql -c "ALTER USER pharmstock_user CREATEDB;"
```

### 3. Set Up the Backend Environment

```bash
git clone https://github.com/Khatchi/pharmstock-inventory-system.git
cd pharmstock-inventory-system/backend

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 4. Configure `.env`

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Set at minimum these variables in `backend/.env`:
- `SECRET_KEY`: a long random secret string (e.g., generated with `python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`).
- `DEBUG`: `True` for local development, `False` in production.
- `ALLOWED_HOSTS`: comma-separated hostnames (e.g., `127.0.0.1,localhost`).
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`: PostgreSQL connection settings matching step 2.
- `CORS_ALLOWED_ORIGINS`: comma-separated frontend origins (defaults to `http://localhost:5173,http://127.0.0.1:5173` when `DEBUG=True`, and `[]` when `DEBUG=False`).

### 5. Run Migrations, Create an Admin User, and Start the Server

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

The API will be available at `http://127.0.0.1:8000/api/v1/` and Swagger UI at `http://127.0.0.1:8000/swagger/` (when `DEBUG=True`).

## Running the Tests

From `backend/` with the virtual environment activated:

```bash
python manage.py test -v 2
```

All **73** tests pass across `authentication` (21), `inventory` (41), `reports` (7), and `suppliers` (4).

## Makefile

A root `Makefile` wraps common local, quality, and Docker commands and runs tools through `backend/venv/bin/` without requiring manual virtualenv activation. Run `make help` to list every target:

- **Setup & local dev:** `make venv`, `make install`, `make env`, `make migrate`, `make run`, `make test`
- **Quality & CI:** `make lint`, `make audit`, `make schema`, `make ci`
- **Docker:** `make up`, `make down`, `make docker-test`

## Testing and Quality Notes

- **Covered:** JWT issue/refresh/rotation/blacklisting, logout revocation, `/me/`, password change & validators, role-based access control across all apps, `UserViewSet` self/last-admin/409 protections, atomic stock updates & rollbacks, 15 PostgreSQL `CheckConstraint`s, batch date/quantity/expiry/recall rules (including `expiry_date == today`), category cycle protection & level cascading, automated stock alerts, synchronous CSV report generation with formula sanitization & scoping, `/health/`, throttling, and Swagger `DEBUG` gating.
- **Not covered:** True multi-threaded concurrency stress tests on `select_for_update()`, `ReportViewSet` filtering/ordering edge cases, and frontend tests (frontend is not yet implemented).

## Project Status

- **Backend API:** Complete.
- **Containerisation:** The backend (`gunicorn` on Python 3.12-slim) and PostgreSQL 16 database run with `docker compose` via `docker-compose.yml` and `backend/Dockerfile`; see [docs/docker.md](docs/docker.md).
- **CI:** GitHub Actions (`.github/workflows/ci.yml`) runs `ruff`, `pip-audit`, `manage.py check`, `manage.py makemigrations --check --dry-run`, and `manage.py test` against PostgreSQL 16 on every push and pull request to `main`.
- **Frontend (`frontend/`):** Contains only an empty Vite + React + TypeScript scaffold (29 empty placeholder files); UI implementation is planned.

### Known Limitations

- **Physical inventory counts (`reconcile_count`):** Recording a count discrepancy in `apps/inventory/services.py` updates `InventoryItem.current_stock`, sets `last_counted`, and logs an `ADJUST` `StockTransaction`, but does not adjust individual `BatchInfo.current_quantity` rows. If an item tracks multiple batches, batch quantities must be adjusted separately via batch-level transactions.

## Author

- **Name:** Solomon Ngwu
- **GitHub:** https://github.com/Khatchi/pharmstock-inventory-system
- **LinkedIn:** https://www.linkedin.com/in/solomonngwu
