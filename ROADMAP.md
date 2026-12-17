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
| 5 | [End-to-end tests against a real server](#5-end-to-end-tests-against-a-real-server) | Small (what is left) | No | No |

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

**Done.** The `tests/e2e/` suite starts `uvicorn asgi:app` as a subprocess and covers startup,
configuration, the health endpoints, the `307` and `405` responses on the wire, a lending journey,
data surviving a restart, graceful shutdown and the telemetry flush. It has its own CI job and is
described in [TESTING.md](TESTING.md). Writing it led to three application changes: the database
URL from `LIBRARY_DATABASE_URL`, the health endpoints, and flushing the telemetry on shutdown.

**Still open, found on the way:**
- `GET /books` without the trailing slash answers `307` to `/books/`. The suite pins this
  behaviour, but the trailing slash is not a documented rule. Decide whether it stays a rule or
  both URL forms are accepted.
- `create_app(db_engine=...)` creates the tables on the engine it is given, but requests still
  use the module-level engine unless `get_db` is overridden. The test fixtures always override
  it, which hides this. `get_db` should take its engine from the app.

## 6. Contract tests: stateful mode
**Stateless part done.** `tests/contract/` (Schemathesis) checks every endpoint against the OpenAPI
document, see [TESTING.md](TESTING.md).
**Still open:**
- Stateful testing (create, read, borrow, delete in one sequence) needs OpenAPI `links` between
  the operations. Without them Schemathesis cannot chain the calls.
- `PATCH /books/available` answers `422`, not `405`, because it matches `/{book_id}`. The contract
  suite switches the `unsupported_method` check off for this reason.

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
- **Paging order is pinned only on PostgreSQL.** Removing `order_by(...id)` from the list queries
  breaks no SQLite test, because SQLite returns rowid order for a full scan anyway, so `mutmut`
  (SQLite only) counts it as an equivalent mutant. The PostgreSQL run does catch it.
- **PostgreSQL is tested, not yet the default.** The constraint, listing, transaction,
  concurrency and isolation tests run on both databases (`-m postgres`, and a CI job).
  `LIBRARY_DATABASE_URL` already accepts a PostgreSQL URL, but `psycopg` is only a dev
  dependency and there are no migrations (see 1). The service unit tests and `mutmut` still
  run on SQLite only.
- **No retry on serialization errors.** Under `REPEATABLE READ` or `SERIALIZABLE` PostgreSQL
  fails a conflicting write with SQLSTATE 40001, which would become a `500`. The default
  `READ COMMITTED` does not, and the application relies on it. Changing the isolation level
  would need a retry (see `tests/integration/test_isolation_levels.py`).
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
