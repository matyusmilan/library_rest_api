# Roadmap: possible further development

What the API does today is described in [README.md](README.md), and how it is tested in
[TESTING.md](TESTING.md). This page lists what is **not** done, why it matters, and what each item
would involve. Nothing here is started.

| # | Item | Size | Breaking for clients? | Needs a schema change? |
|---|---|---|---|---|
| 1 | [Database migrations (Alembic)](#1-database-migrations-alembic) | Medium | No | No (it manages them) |
| 2 | [Due dates and late returns](#2-due-dates-and-late-returns) | Medium | No (new fields) | Yes |
| 3 | [API versioning](#3-api-versioning) | Small | Yes (every URL) | No |
| 4 | [Authentication and authorisation](#4-authentication-and-authorisation) | Large | Yes (`borrow` and `return` bodies) | Yes |
| 5 | [End-to-end tests against a real server](#5-end-to-end-tests-against-a-real-server) | Medium | No | No (small app changes first) |

**Suggested order: 1, 2, 3, 4.** Item 5 is independent and can be done at any time. Migrations come first because due dates change the schema and
need existing loans to be filled in. Versioning comes before authentication because
authentication changes the borrow and return request bodies, and that change belongs in a new
version.

## 1. Database migrations (Alembic)

**Today:** tables are created with `create_all`, which never alters an existing table. Changing
the schema means deleting `library.db`. This already happened once, when the single
`is_borrowed` flag became copy counts and a `loans` table.

**Approach**
- Add Alembic with a baseline migration that matches the current models, then one migration per
  schema change. The app would run `alembic upgrade head` instead of `create_all` on startup.
  Tests can keep `create_all` for speed.
- SQLite cannot alter most constraints in place, so migrations need Alembic's batch mode
  (`render_as_batch=True`), which rebuilds the table. Batch mode can only drop constraints that
  have a name. Only `ck_books_available_within_total` and the loan index are named today, so set
  a `naming_convention` on the metadata **before** writing the baseline.

**Tests to add:** `upgrade head` and `downgrade base` on a temporary database, and a check that
autogenerate finds no difference between the migrated schema and the models. Run both in CI.

**Decide:** whether to keep supporting SQLite after a move to PostgreSQL, since batch mode is
only needed for SQLite.

## 2. Due dates and late returns

**Today:** a loan stores `borrowed_at` and `returned_at`. There is no deadline, so nothing is
ever late.

**Approach**
- Add a nullable `due_at` (using the `UTCDateTime` type) to `Loan`. A loan is overdue while
  `returned_at` is empty and `due_at` is in the past, and returned late when `returned_at` is
  after `due_at`.
- Return `due_at` and a computed `is_overdue` from `GET /borrowers/{id}/loans`. Add a way to find
  overdue loans, for example `GET /loans?overdue=true`, which also gives the library a view across
  all borrowers.
- The migration must give existing active loans a `due_at`. This is why item 1 comes first.

**Decide**
- One fixed loan period from configuration, or a period sent with the borrow request?
- Renewals (extending `due_at`): in scope or not?
- Fines are a different feature. Keep them out unless asked for.

**Tests to add:** overdue and returned-late edge cases with a controllable clock (inject "now"
instead of calling `datetime.now` inside the service), and a rule that returning a late loan still
succeeds.

## 3. API versioning

**Today:** URLs have no version, for example `/books/`.

**Approach:** include the routers under `/api/v1`. The problem `type` identifiers
(`urn:library:problem:...`) do not contain a path, so they stay valid. `Location` headers are
built from the route names, so they pick up the prefix by themselves.

**Costs**
- Every URL changes, so the README examples change too.
- The integration tests reach the API through the clients in `tests/support/clients.py`, so the
  prefix changes there and in the request lines pinned by `tests/unit/test_support.py`. What
  still needs hand editing is small: the wire-level tests that send raw paths, and the
  assertions on `instance` and `Location`.
- Decide whether the unversioned URLs keep working for a while, with a deprecation notice.

## 4. Authentication and authorisation

**Today:** there is none. Anyone can borrow or return in anyone's name by sending any
`borrower_id`, and anyone can delete a book.

**Approach**
- Two roles: a **member** acts on their own loans, a **librarian** manages books and borrowers
  and can act for anyone. A member's `borrower_id` comes from the token, so the field disappears
  from their borrow and return bodies. This is the breaking change that item 3 prepares for.
- Link a borrower to a login (the e-mail is already unique). Use FastAPI's OAuth2 security
  helpers with short-lived tokens, hashed passwords, and secrets read from the environment, never
  from the code.

**Tests to add:** a matrix of role against endpoint that expects `401` and `403` where due, plus
a check that a member cannot read or change another member's loans. Keep the Bandit job.

**Decide:** where users and passwords live, and whether sign-up is open or librarian-only.

## 5. End-to-end tests against a real server

**Today:** every integration test runs the application in-process through `TestClient`. There is
no network, no `uvicorn`, and the real entry point (`asgi.py`) with its default configuration
is never started by a test.

**What in-process tests cannot show.** Found by starting a real `uvicorn` by hand:
- `GET /books` without the trailing slash answers `307` to `/books/`. `TestClient` follows the
  redirect silently, so no test sees it, and the trailing slash is not a documented rule.
- The database path is relative to the server's working directory (`sqlite:///./library.db`),
  and there is no environment configuration, so a separate test database is not possible without
  a trick.
- `create_app(db_engine=...)` creates the tables on the engine it is given, but requests still
  use the module-level engine unless `get_db` is overridden. The test fixtures always override
  it, which hides this.
- After `SIGTERM` the server shuts down cleanly (and exits with `-15`), but a borrow made just
  before it printed neither its span nor its metric, so the telemetry buffer seems not to be
  flushed on shutdown. This was seen in one run; an end-to-end test should confirm it.

**Approach:** a thin `tests/e2e/` suite that starts `uvicorn` as a subprocess on a free port with
a temporary database, waits for readiness by polling, and talks to it with an `httpx2.Client`
that has a `base_url`. The same `BookClient` and `BorrowerClient` as the other tests work
unchanged. About a dozen tests: startup, configuration, a full journey, data surviving a restart,
the `307` and `405` responses on the wire, shutdown and telemetry. No `import app` in that
folder, so it stays black box. Run it as its own CI job.
**Done so far:** the `tests/e2e/` suite (startup, health, HTTP protocol, a lending journey, restart persistence, graceful shutdown) and its CI job. Still to do: telemetry flush and configuration tests (restart persistence and graceful shutdown are covered).

**Needs small changes in the application first:** `get_db` taking its engine from the app, and
flushing telemetry on shutdown (the database URL from `LIBRARY_DATABASE_URL` and the health
endpoints are done).

**Decide:** whether the `307` stays as a documented rule or both URL forms are accepted.

## Other known gaps

None of these is urgent. Each is a real limit, found while building this.

- **PATCH is last write wins.** Stock changes are atomic, but two clients editing the same text
  field overwrite each other. `ETag` with `If-Match` (`412` or `428`) would prevent it.
- **Offset paging shifts.** A loan added between two page requests moves later pages by one, and
  large offsets get slower. Cursor paging (`?after_id=`) fixes both, and is worth it only if the
  data grows.
- **Deleting a book or borrower deletes its returned-loan history.** This was a deliberate
  choice. Revisit it (soft delete, or keeping loans without personal data) before storing
  anything that must be kept for audit.
- **No search.** Lists have no title, author or ISBN filter. `/books/available` is the only filter.
- **Loan history shows only `book_id`.** Embedding the title and author would save the client one
  lookup per row.
- **Telemetry is console-only.** Production needs an OTLP exporter chosen from the standard
  `OTEL_EXPORTER_OTLP_*` environment variables, more metrics (returns, active loans), and log
  lines that carry the trace id. `configure_otel()` has no test by design.
- **Paging order is not tested.** Removing `order_by(...id)` from the list queries breaks no
  test, because SQLite returns rowid order for a full scan anyway. Mutation testing found this,
  and the line is marked as an equivalent mutant on SQLite. On another database the order would
  be undefined without it, so a test run on PostgreSQL would be needed to pin it.
- **SQLite only.** PostgreSQL supports the conditional `UPDATE` and the partial unique index, and
  the foreign-key pragma is already guarded to SQLite. It would need a database service in CI,
  and would make the concurrency tests stricter, because it takes real row locks.
- **Unit tests of the services mock the database session.** They check the order of calls, not
  the behaviour, so they break when the code is reorganised. The integration and concurrency
  tests carry the real guarantees. Running the service tests against in-memory SQLite would be
  sturdier.
- **`405` shows an incomplete `Allow` header.** For `DELETE /borrowers/` it lists only `GET`, not
  `GET, POST`. This comes from Starlette when several routes share one path.

## Deliberately not done

- **A repository layer.** Correct lending depends on the exact conditional `UPDATE ... WHERE
  available_copies > 0`. An abstraction would either leak the SQL or hide the guarantee.
- **Tracking physical copies.** Copies of a title are interchangeable, so a counter is enough
  (see "Business rules" in the README).
