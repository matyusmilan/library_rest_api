# Library Management System

A RESTful API for managing a library's books and borrowers, built with **FastAPI**, **SQLAlchemy**, and **SQLite**.

## Features

- **Books**: list all books, add a book with several copies, borrow a copy, return a copy
- **Borrowers**: register a borrower, retrieve borrower details, list a borrower's currently borrowed books
- **OpenTelemetry**: a span on the borrow operation and a `books.borrowed_total` counter metric
- **Tests**: unit tests (service layer, mocked DB), integration tests (full HTTP stack, in-memory SQLite), and security/boundary tests (input validation, SQL injection resistance, HTTP robustness)
- **Static security analysis**: Bandit scans the application code on every CI run

## Requirements

- Python ≥ 3.12
- [uv](https://docs.astral.sh/uv/) – install with:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## Setup

```bash
git clone git@github.com:matyusmilan/library_rest_api.git
cd library_rest_api

# Install all dependencies (including dev tools)
uv sync --extra dev
```

## Running the application

```bash
uv run uvicorn asgi:app --reload
```

The API is available at `http://localhost:8000`.  
Interactive docs (Swagger UI): `http://localhost:8000/docs`  
Alternative docs (ReDoc): `http://localhost:8000/redoc`

The SQLite database file (`library.db`) is created automatically in the project directory on first run.
To use another database, set `LIBRARY_DATABASE_URL` (a SQLAlchemy URL, for example `sqlite:////tmp/library.db`) before starting the server.

## API endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/books/` | List every book in the library |
| `GET` | `/books/available` | List books with at least one copy available to borrow |
| `GET` | `/books/{book_id}` | Get one book |
| `PATCH` | `/books/{book_id}` | Change the title, author, ISBN or total copies |
| `DELETE` | `/books/{book_id}` | Delete a book (`204`) |
| `POST` | `/books/` | Add a new book (`201`, `Location` header) |
| `POST` | `/books/{book_id}/borrow` | Borrow a copy of a book |
| `POST` | `/books/{book_id}/return` | Return a borrowed copy |
| `GET` | `/borrowers/` | List borrowers |
| `POST` | `/borrowers/` | Register a new borrower (`201`, `Location` header) |
| `GET` | `/borrowers/{borrower_id}` | Get borrower details |
| `PATCH` | `/borrowers/{borrower_id}` | Change the name or email |
| `DELETE` | `/borrowers/{borrower_id}` | Delete a borrower (`204`) |
| `GET` | `/borrowers/{borrower_id}/books` | List the books a borrower holds right now |
| `GET` | `/borrowers/{borrower_id}/loans` | A borrower's loan history, returned loans included |
| `GET` | `/health/live` | Liveness: the process answers (`200`, `{"status": "ok"}`), no database access |
| `GET` | `/health/ready` | Readiness: the database answers a trivial query (`200`), otherwise `503` problem document |

All list endpoints take `limit` (1-100, default 50) and `offset` (default 0) and return items
ordered by ID, for example `GET /books/available?limit=10&offset=20`. Invalid values return `422`.
The loan history is the one exception: it lists the **newest loan first**. A loan with
`returned_at: null` is still active, and timestamps are UTC (`2026-05-01T10:30:00Z`).

**Trailing slash.** The paths are exactly as listed: the two collection URLs end with a slash
(`/books/`, `/borrowers/`), the others do not. OpenAPI and RFC 3986 treat `/books` and `/books/`
as different paths, so the OpenAPI document lists only the form above. The other form is not part
of the contract. The server answers it with a `307` redirect (it keeps the method and the body), and
clients should call the documented form directly.

## Errors

Every error is an [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem document with the
content type `application/problem+json`:

```json
{
  "type": "urn:library:problem:no-copies-available",
  "title": "No copies available",
  "status": 409,
  "detail": "No copies of book with id 1 are available.",
  "instance": "/books/1/borrow"
}
```

`type` is a stable identifier clients can switch on, `title` is the same for every occurrence of
a type, `detail` describes this one, and `instance` is the request path.

| Status | `type` (after `urn:library:problem:`) |
|---|---|
| 404 | `book-not-found`, `borrower-not-found`, `loan-not-found` |
| 409 | `duplicate-isbn`, `duplicate-email`, `no-copies-available`, `already-borrowed-by-borrower`, `total-copies-below-loans`, `book-has-active-loans`, `borrower-has-active-loans` |
| 422 | `validation-error`, with an `errors` list |
| other | `about:blank`: errors raised by the framework (unknown route, wrong method) and `500`, with the status text as `title` |

A `422` lists each problem as `{"loc": ["body", "title"], "msg": "...", "type": "..."}`. The
rejected input is not echoed back, and a `500` never exposes internals.

> **Changed in this version:** `detail` used to be a list on `422`. It is now a string, and the
> list moved to `errors`.

### Example requests

**Add a book**
```bash
curl -s -X POST http://localhost:8000/books/ \
  -H "Content-Type: application/json" \
  -d '{"title": "Clean Code", "author": "Robert C. Martin", "isbn": "978-0-13-235088-4", "total_copies": 3}' | jq
```

**Register a borrower**
```bash
curl -s -X POST http://localhost:8000/borrowers/ \
  -H "Content-Type: application/json" \
  -d '{"name": "Alice Smith", "email": "alice@example.com"}' | jq
```

**Borrow a book**
```bash
curl -s -X POST http://localhost:8000/books/1/borrow \
  -H "Content-Type: application/json" \
  -d '{"borrower_id": 1}' | jq
```

**Return a book**
```bash
curl -s -X POST http://localhost:8000/books/1/return \
  -H "Content-Type: application/json" \
  -d '{"borrower_id": 1}' | jq
```

**List books borrowed by a borrower**
```bash
curl -s http://localhost:8000/borrowers/1/books | jq
```

## Business rules

A library usually owns several copies of the same book, and it does not matter which physical
copy a reader takes. The API therefore models a **title** with a number of interchangeable copies,
not individual copies.

| Rule | Behaviour |
|---|---|
| Copies | `POST /books/` takes `total_copies` (1-1000, default 1). A book reports `total_copies` and `available_copies`. |
| One copy per title per borrower | A borrower may hold **at most one copy of a given title at a time**. A second borrow of the same title returns `409`. The same borrower can borrow *different* titles, and can borrow the title again after returning it. |
| Borrow | `404` if the book or borrower does not exist. `409` if the borrower already holds a copy, or if no copy is available. |
| Return | Closes the borrower's active loan and frees one copy. `404` if the book, the borrower or the borrower's active loan does not exist. Returning twice returns `404`. |
| E-mail | One pattern, enforced by the API and shown in OpenAPI (`pattern`, `maxLength` 254): ASCII letters, digits and `_ % + -` in the local part with dots only between parts, and a domain of dot-separated labels ending in a TLD of at least two letters. Anything else is `422`. The domain is stored in lower case, so `Pat@X.com` and `Pat@x.com` are one address (`409` on a duplicate). It checks the form, not that the address exists. |
| Update | `PATCH` takes only the fields to change: at least one, none of them `null`. `409` if the ISBN or email belongs to someone else. Changing `total_copies` moves `available_copies` by the same amount, and returns `409` if the new total is below the copies currently on loan. When any part fails, nothing is changed. |
| Delete | Returns `204`, and the returned-loan history is deleted with the record. `409` while a copy of the book is on loan, or while the borrower holds a book. |
| Invariant | `available_copies == total_copies - active loans`, always. |
| Not covered yet | Due dates and late returns. A loan records `borrowed_at` and `returned_at` only. |

Borrowing and returning are atomic. A loan is stored in its own table (`loans`) and the copy
counter is changed with a conditional `UPDATE ... WHERE available_copies > 0` in the same
transaction, so concurrent requests cannot hand out the last copy twice (covered by
`tests/concurrency/test_concurrency.py`, which runs real threads against a file-based database). Two database
constraints back this up: a `CHECK` that keeps `0 <= available_copies <= total_copies`, and a
partial unique index that allows only one active loan per borrower and title.

> **Upgrading from an earlier version:** the schema changed (`books.is_borrowed` and
> `books.borrower_id` were replaced by copy counts and a `loans` table). The app creates
> tables with `create_all` and has no migrations, so delete an old `library.db` and let the app
> create a new one.

## Running tests

```bash
# Unit tests only (fast, no server or DB required)
uv run pytest tests/unit/ -v

# Integration tests only (full HTTP stack, in-memory SQLite)
uv run pytest tests/integration/ -v

# Security, concurrency (real threads, file-based SQLite)
uv run pytest tests/security/ -v
uv run pytest tests/concurrency/ -v

# End-to-end: a real uvicorn subprocess with a temporary database (not part of the default run)
uv run pytest -m e2e -v

# PostgreSQL: the same scenarios against a real server (needs Docker, or set
# LIBRARY_TEST_POSTGRES_URL); not part of the default run
uv run pytest -m postgres -v

# Contract tests: Schemathesis checks the API against its own OpenAPI document (not part of the default run)
uv run pytest -m contract -v

# Property-based tests: a Hypothesis state machine checks the lending rules (not part of the default run)
uv run pytest -m property -v
# Select a suite by marker: unit, integration, security, concurrency, property, contract, e2e, postgres
uv run pytest -m "unit or integration"

# All tests with coverage report (fails below 90%, branch coverage on)
uv run pytest --cov=app --cov-report=term-missing

# Mutation testing: do the tests notice deliberate bugs? (about 2-3 minutes)
uv run mutmut run
```

Line coverage is 98% (the build fails below 90%), and mutation testing kills all 578 mutants:
the tests do not only run the code, they notice when it is changed. For a full description of
every test case, see [TESTING.md](TESTING.md). For the reasoning behind the test levels, see
[TEST_STRATEGY.md](TEST_STRATEGY.md).

CI builds an [Allure report](TESTING.md#allure-report) from every job and publishes it to GitHub
Pages on each push to `main`: <https://matyusmilan.github.io/library_rest_api/>.

## Security analysis

```bash
# Static analysis with Bandit (checks for common security issues)
uv run bandit -r app/ -c pyproject.toml
```

Bandit scans the `app/` directory for common security issues (hardcoded credentials, insecure functions, SQL injection patterns, etc.). It runs automatically in CI on every push and PR.

The locked dependencies are checked for known vulnerabilities with `uv audit` (experimental in uv). It runs in CI on every push and PR, and every Monday, because a new advisory can appear without a change in the code. Dependabot opens a pull request when a newer version of a dependency or a GitHub Action exists.

```bash
uv audit
```

The tests also include a dedicated security suite (`tests/security/test_input_validation.py`) covering:
- Input boundary validation (min/max length, field constraints)
- ISBN format validation (ISBN-10 and ISBN-13)
- SQL injection resistance (tautology, stacked queries, UNION-based payloads)
- HTTP robustness (missing/wrong Content-Type, malformed JSON, empty body)

## Linting and formatting

```bash
# Check for lint issues
uv run ruff check .

# Auto-fix lint issues
uv run ruff check . --fix

# Format code
uv run ruff format .
```

### Pre-commit hooks

Install the hooks once, after `uv sync --extra dev`:

```bash
uv run pre-commit install
```

On every commit they run Ruff (lint with fix, and format), check that `uv.lock` matches
`pyproject.toml`, refuse Hungarian text (everything in the repository is English), check YAML and
TOML, and refuse a commit message that is not in conventional commits format (`feat:`, `fix:`,
`docs:` and so on). The hooks are quick and never run the tests. CI runs the same hooks on all
files, so a commit made with `--no-verify` is still caught. To run them by hand on everything:
`uv run pre-commit run --all-files`.

## Project structure

```
library/
├── app/
│   ├── main.py              # FastAPI app factory (create_app)
│   ├── telemetry.py         # OpenTelemetry setup (console exporters)
│   ├── database.py          # SQLAlchemy engine and session
│   ├── exceptions.py        # Domain exceptions raised by the services
│   ├── error_handlers.py    # Turns every error into an RFC 9457 problem document
│   ├── models/
│   │   ├── book.py          # Book ORM model (title with total/available copies)
│   │   ├── borrower.py      # Borrower ORM model
│   │   ├── loan.py          # Loan ORM model (one borrowed copy, active until returned)
│   │   └── types.py         # UTCDateTime column type (timezone-aware UTC on SQLite too)
│   ├── schemas/
│   │   ├── book.py          # Book Pydantic schemas
│   │   ├── borrower.py      # Borrower Pydantic schemas
│   │   ├── loan.py          # Loan history response
│   │   ├── patch.py         # Base class for PATCH bodies
│   │   └── problem.py       # Problem document schemas (for the OpenAPI docs)
│   ├── routers/
│   │   ├── books.py         # /books endpoints
│   │   └── borrowers.py     # /borrowers endpoints
│   └── services/
│       ├── book_service.py      # Catalogue: books, ISBN uniqueness, stock size
│       ├── borrower_service.py  # Catalogue: borrowers, email uniqueness
│       └── loan_service.py      # Borrow, return, a borrower's books + OTel instrumentation
├── tests/
│   ├── unit/                # Service-layer tests with mocked DB
│   ├── integration/         # HTTP tests with in-memory SQLite, written against the API clients
│   ├── property/            # Hypothesis state machine: lending rules against a model
│   ├── contract/            # Schemathesis: the API against its own OpenAPI document
│   └── support/             # API clients, payload builders and problem assertions for the tests
├── .github/workflows/
│   ├── ci.yml               # Run tests on every push/PR
│   └── lint.yml             # Ruff lint, format check, and Bandit security scan
├── TEST_STRATEGY.md         # Why the project is tested this way: levels, risks, decisions
├── TESTING.md               # Every test case, in tables
├── ROADMAP.md               # What is not done yet, and what each item would involve
├── pyproject.toml           # Dependencies, Ruff config, pytest config
└── uv.lock                  # Locked dependency versions
```

## Further development

Due dates, database migrations, API versioning and authentication are not implemented. See
[ROADMAP.md](ROADMAP.md) for what each would involve, together with the known limits of the
current version.

## OpenTelemetry

The application uses console exporters by default (output visible in the terminal). In production, replace `ConsoleSpanExporter` and `ConsoleMetricExporter` in `app/telemetry.py` with an OTLP exporter pointing at your collector.

**Instrumentation choices:**

- **Span – `book.borrow`**: wraps the entire borrow operation (DB lookups + write). This is the most critical write path: it enforces business rules (book and borrower exist, the borrower does not already hold a copy, a copy is available) and mutates state. A span here lets you observe latency, error rate, and the specific failure mode in your tracing backend: a domain error marks the span as ERROR and records the exception, so "no copies left" is distinguishable from "borrower not found".

- **Counter – `books.borrowed_total`**: incremented on every successful borrow. This drives inventory dashboards and capacity planning (e.g. alert if the borrow rate drops unexpectedly, indicating a service degradation rather than genuine low demand).
