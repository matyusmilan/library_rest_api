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
| 5 | [Performance tests (Locust)](#5-performance-tests-locust) | Medium | No | No |
| 6 | [Reliability and fault injection](#6-reliability-and-fault-injection) | Medium | Maybe (a new `503` response) | No |
| 7 | [Test client coverage check](#7-test-client-coverage-check) | Small | No | No |
| 8 | [Mutation testing in CI](#8-mutation-testing-in-ci) | Small | No | No |

**Suggested order: 1, 2, 3, 4.** Migrations come first because due dates change the schema and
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

## 5. Performance tests (Locust)

**Today:** the tests show that the lending rules hold, but nothing measures speed. The
concurrency and property suites check races on a small scale, not under sustained load with many
users. This item is independent of 1 to 4 and can be done at any time.

**Approach**
- A small `performance/` directory next to `tests/`, outside the default pytest run:
  `locustfile.py`, a `scenarios/` package (`browse_books.py`, `borrow_return.py`,
  `mixed_workload.py`) and a `README.md`. It must not import from `app`, like `tests/support/`.
- Three scenarios, each runnable alone: **browse** (list books, a borrower's loan history),
  **borrow/return**, and **mixed** (reads and writes in a configurable ratio, for example 80/20).
  The mixed one uses a small hot set of titles (for example 5 titles with 2 or 3 copies) so many
  users compete for the same copies.
- A real uvicorn server, like the `e2e` suite. Test data is created through the API in
  `test_start`. Every virtual user has its own `borrower_id`, so "already holds a copy" only
  appears on purpose.
- Measure requests per second, p50, p95 and p99 latency, error rate and the number of concurrent
  users. Locust cannot see connections, so connection behaviour is observed indirectly: 5xx
  responses, latency as the user count grows (a pool running dry shows as a sudden jump), and on
  PostgreSQL a `pg_stat_activity` query after the run.
- **Count outcomes in three groups** with `catch_response`: success (2xx), an expected business
  refusal (404 and 409, counted separately) and a real failure (5xx, timeout, network error).
  Only the last group is the error rate. Otherwise contention on the hot titles would look like
  errors.
- **Check the invariants after the run** (`test_stop`, through the API): `0 <= available_copies
  <= total_copies` for every book, `available == total - active loans`, no borrower holds two
  copies of a title, and the client-side count (successful borrows minus successful returns)
  matches the copies on loan. A violation makes Locust exit with a non-zero code.
- Run it first against file-based SQLite (a single writer, so `database is locked` errors and
  latency jumps are expected under write load). PostgreSQL is a second mode, where pool exhaustion
  (5 connections plus 10 overflow, 30 s timeout) can be seen.
- Add Locust as a separate optional dependency group (`perf`), because it pulls in gevent and
  should not slow down the `dev` install or the normal CI jobs.

**CI:** a separate workflow started by hand (`workflow_dispatch`), with a short, light run. The
HTML report is kept as an artifact. The gate is the invariant check and the absence of 5xx
responses, not a latency threshold, because a shared runner is too noisy and the load generator
and the server share the same CPU.

**Documentation:** `performance/README.md` records the measuring environment (machine, cores,
database, number of workers), because the numbers only compare against each other. Add a short
link in `README.md`, a section in `TESTING.md`, and the commands and layout in the project
steering file.

**Decide:**
- Whether the OTel console exporter stays on during a run. It writes to the console and distorts
  latency. Switching it off may need a small environment switch in `asgi.py`. The alternative is
  to leave it on and document its effect.
- Whether a metrics endpoint (pool size, connections in use) is worth adding later. It is a
  separate feature, not part of this item.
- Whether one `locustfile.py` with three classes is enough, instead of the `scenarios/` package.

## 6. Reliability and fault injection

**Today:** the tests cover the "clean" errors (validation, `404`, `409`). One test checks that an
unexpected exception gives a generic `500` problem document
(`test_unexpected_error_is_a_generic_problem_document`), and one that the API keeps working after
a failed insert. Nothing simulates a broken database. Three facts matter for the design:
- **A database failure looks like a programming error.** A lost connection (`OperationalError`)
  and a timeout both end in the generic `Exception` handler, so the client gets the same `500` as
  for a bug. It cannot tell whether a retry makes sense.
- **There are no timeouts or health checks on the engine.** No `pool_pre_ping`, no explicit
  timeout. SQLite waits 5 s for a lock by default. On PostgreSQL a request waits up to 30 s for a
  free pooled connection. A slow database therefore holds requests for a long time before any
  error appears.
- **A failing `commit` is untested.** Borrowing is an insert plus a conditional `UPDATE` in one
  transaction, so "the database is unchanged after a failed commit" is the most valuable check.

**Approach**
- A new `tests/fault/` suite (marker `fault`). The faults are injected without changing the
  application, with SQLAlchemy events on the test engine or by replacing a function:

  | Fault | How it is simulated | What is checked |
  |---|---|---|
  | Connection lost | An event (`before_cursor_execute`) raises `OperationalError`, or `engine.dispose()` between requests | Status, problem document, the next request works |
  | Slow database | The event sleeps | The answer is late but correct, and the timeout behaviour is as decided below |
  | Timeout | `OperationalError` with a timeout message, or SQLite `timeout=0` while another connection holds a lock | Same as above |
  | Failed commit | An event on `commit` raises | Every table is unchanged |
  | Unexpected exception | A service function is replaced with `monkeypatch` | A generic `500`, nothing leaked |
  | Server restart under load | A real uvicorn subprocess (next to the `e2e` suite), `SIGTERM` and `SIGKILL` while requests are in flight | The data is consistent and the restarted server answers |

- Every fault is checked on four points:
  1. **Status code and `application/problem+json`**, with the expected `type`.
  2. **No leak.** The raw body (`response.text`, not only `detail`) holds no exception text, SQL,
     table or column name, file path or stack trace. Put a marker such as `SECRET_TABLE_xyz` in
     the injected error message and assert that it never appears.
  3. **Consistency.** A snapshot of all tables before and after (the `check()` idea from the
     property suite), and `available == total - active loans`.
  4. **Recovery.** With the fault switched off, the next request succeeds, so the pool is not left
     with broken connections.
- Where a connection fault needs a pool, use a file-based database through a fixture of its own,
  like `tests/concurrency/`. The in-memory `StaticPool` engine has a single connection and
  behaves differently.

**Dilemmas**
- **`503` or stay with `500`?** A `503` with a `Retry-After` header tells the client that a retry
  is sensible, and it separates infrastructure faults from bugs. The cost: a new problem type
  (for example `urn:library:problem:service-unavailable`) is part of the API contract, and the
  error handler must decide which SQLAlchemy errors count as "unavailable". `IntegrityError` must
  not, because it is already handled as a business conflict.
- **Add timeouts and `pool_pre_ping`?** Without them the tests only document a long wait. With
  them the application behaviour changes, and the values (and the SQLite and PostgreSQL
  difference) must be chosen and documented.
- **Test first, then change?** Proposed order: tests that pin down today's behaviour, then the
  application change (`503`, timeouts), with the tests updated in the same commit.
- **`SIGKILL` and SQLite.** After a kill, consistency rests on SQLite's own journal, not on our
  code. The test is still worth showing, but it proves the database, not the application. State
  this in `TESTING.md`.
- **Speed and flakiness.** The in-process simulations are fast and deterministic. The restart test
  is slow and sensitive to timing. Keep it apart and opt-in.

**Proposals**
- Run the in-process `fault` tests in the default run (they are fast). Keep only the server
  restart test opt-in, together with `e2e`.
- Start with SQLite. Run the same scenarios on PostgreSQL later, through the existing `postgres`
  marker, because the connection errors differ (`SQLITE_BUSY` against `psycopg` errors).
- Document the new error type in the README error table and in the project steering file, and
  add the suite to `TESTING.md` and CI.

**Decide:**
1. `503` with `Retry-After` for database failures, or keep the generic `500`?
2. Set timeouts and `pool_pre_ping` on the engine? With which values?
3. Is the `fault` suite part of the default run, with only the restart test opt-in?
4. SQLite only in the first round, or PostgreSQL as well?

## 7. Test client coverage check

**Today:** two tests guard the test support layer, and a gap sits between them.
- `test_openapi_lists_exactly_the_documented_endpoints` pins the exact list of endpoints, so a
  new route fails it until the list is updated.
- `test_client_method_sends_the_documented_request` (`tests/unit/test_support.py`) checks, for
  each row of its `REQUESTS` table, the request a client method sends.

Nothing connects the two. A new endpoint can be added to the pinned list while no client method
exists for it, and every test stays green. The rule "a new client method needs a row in
`test_support.py`" is only a convention, so a method without a row is not noticed either. The
integration tests then drift back to raw `client.post(...)` calls for the new endpoint, which is
the thing the support layer exists to prevent.

**Approach**
- One test that reads `/openapi.json` (through the `client` fixture, like `test_openapi.py`, so
  `tests/support/` still does not import from `app`) and checks, in both directions:
  1. **Every OpenAPI operation (method and path) is covered by a client method.**
  2. **Every public client method is covered by a row in `REQUESTS`**, found with `inspect`
     over `BookClient`, `BorrowerClient` and `HealthClient`, so a method without a row fails.
- The link is the `REQUESTS` table, which already holds the method and the path of each client
  method. The check compares those pairs with the OpenAPI operations. A path with an id
  (`/books/1`) is matched to its template (`/books/{book_id}`) by pattern.
- A small, explicit **allow-list** for operations that are deliberately reached only through the
  raw client, each with a reason in a comment. An empty list is the goal.
- The failure message names the missing operation, for example `no client method for PATCH
  /books/{book_id}`, so the fix is obvious.

**Dilemmas**
- **How to link a method to an operation.** Options: (a) the `REQUESTS` table, no change to the
  clients, but the link is data in a test file; (b) a decorator on each client method
  (`@operation("POST", "/books/")`), explicit and next to the code, but it adds a mechanism to
  `tests/support/`; (c) match the generated `operationId` or the route function name, which
  needs no extra data but breaks silently when a name changes, and the steering file already
  treats route names as stable for another reason. Proposal: (a), because it adds nothing new.
  Move to (b) only if the table becomes hard to keep.
- **Where the check belongs.** In `tests/unit/test_support.py` it sits with the
  other support tests, but it needs the app through the `client` fixture, which is an
  integration concern. `tests/integration/test_openapi.py` fits the fixture and the subject.
  Proposal: put it next to the other OpenAPI tests.
- **Routes outside the schema.** A route with `include_in_schema=False` is not in the OpenAPI
  document, so this check cannot see it. Decide whether such routes may exist at all.
- **Is it too strict?** An endpoint nobody tests through a client is a gap in itself, so a
  failing check is the intended signal. The allow-list keeps it from becoming a reason to
  disable the test.

**Proof that it works:** add a throw-away route, or remove one `REQUESTS` row, and the test must
fail with the message above. Do this once by hand, as the steering file asks for the property
suite.

**Decide:**
1. Link through the `REQUESTS` table (proposed), a decorator, or the operation id?
2. In `test_openapi.py` (proposed) or `test_support.py`?
3. Should an allow-list exist from the start, or only when a real case appears?

## 8. Mutation testing in CI

**Today:** `uv run mutmut run` is a local gate by agreement. Nothing runs it, so nothing notices
when it goes wrong. This already happened: the documented 496 of 496 had silently become 9
surviving mutants and 44 without a test after the code grew (see "Mutation testing" in
`TESTING.md`). The score in four documents was wrong until somebody measured it again by hand.

**Approach**
- A separate workflow, `.github/workflows/mutation.yml`, that uses the shared `setup` action and
  runs `uv run mutmut run --max-children "$(nproc)"`. Never combined with `pytest-xdist`, and
  always from a clean checkout: a cached `mutants/` folder checks mutants against too few tests,
  as the steering file warns.
- **`mutmut run` does not fail on survivors.** It exits non-zero only on its own errors. The gate
  has to read `uv run mutmut results`, which lists every mutant that was not killed (`survived`,
  `no tests`, `timeout`, `suspicious`), and fail the job when the list is not empty. The list goes
  into the run summary so the cause is visible without opening the log, and into an artifact.
- The score (killed of total) is written to the run summary as well, so the number in the
  documents can be compared with a measured one.
- The runner has about half the cores of the development machine, so expect 5 to 8 minutes
  instead of about 3. Measure it on the first run.

**Dilemmas**
- **When to run.** Options: weekly only; on every pull request; on pull requests that touch
  `app/**`, `tests/**`, `pyproject.toml` or `uv.lock`; or a mix. Weekly alone is cheap, but a
  survivor is found days after the change that caused it. A path-filtered pull request run finds
  it before the merge. Dependency pull requests matter too: a new SQLAlchemy or pytest version can
  change which mutants survive. Proposal: start with weekly plus `workflow_dispatch`, measure the
  run time, then add the path-filtered pull request trigger if it stays under about 10 minutes.
- **Threshold.** Zero survivors, or a percentage? Zero keeps the discipline the project already
  has (a gap gets a test, an equivalent mutant gets a `# pragma: no mutate` with a reason).
  A percentage would let the score slide. Proposal: zero.
- **Flaky mutants.** The concurrency tests use real threads, and a loaded runner could make a
  mutant time out or survive by chance. Options: retry only the failing mutants once
  (`mutmut run <names>`) before failing, or fail at once and treat a repeat as a real finding.
  Proposal: fail at once, and add a retry only if a false alarm actually happens.
- **Where the number lives.** `README.md`, `TESTING.md`, `TEST_STRATEGY.md` and the steering file
  all quote a score. Proposal: keep the exact figure only in `TESTING.md` with the date, and say
  "all mutants are killed, checked weekly in CI" elsewhere, so it cannot go stale in four places.
- **Reporting.** A mutation result is not a pytest result, so it does not belong in the Allure
  report. The run summary and the artifact are enough.
- **Telling someone.** A failed scheduled run emails the repository owner. Opening an issue
  automatically is possible, but one more mechanism to maintain. Proposal: email only.

**Proof that it works:** weaken one test on purpose (remove an assertion that kills a mutant) on
a branch and check that the job fails and names the surviving mutant. Do it once by hand.

**Done when:** the workflow runs on schedule and on demand and is green on `main`; the weakened
test makes it fail; the "Mutation testing is not in CI yet" paragraph in `TEST_STRATEGY.md` and
its row in the "Known limits" are replaced by a description of the gate; the CI section of the
steering file lists the workflow.

**Decide:**
1. Weekly and manual first, with the pull request trigger added after measuring (proposed), or
   the path-filtered pull request trigger from the start?
2. Zero survivors as the gate (proposed)?
3. Quote the exact score only in `TESTING.md` (proposed), or keep it in every document?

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
