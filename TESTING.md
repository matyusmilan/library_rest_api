# Test Suite Documentation

The reasoning behind the levels and the decisions is in [TEST_STRATEGY.md](TEST_STRATEGY.md).

The default run has 415 tests: 149 unit, 197 integration, 64 security and 5 concurrency tests.
Four more suites are opt-in, because they are slower or need more than the default setup:

| Suite | Marker | Tests | Section |
|---|---|---|---|
| PostgreSQL | `postgres` | 71 (66 integration and 5 concurrency scenarios, repeated on PostgreSQL) | [PostgreSQL](#postgresql) |
| Property-based | `property` | 1 state machine | [Property-Based Tests](#property-based-tests--hypothesis) |
| Contract | `contract` | 3 | [Contract Tests](#contract-tests--schemathesis) |
| End-to-end | `e2e` | 20 | [End-to-End Tests](#end-to-end-tests--real-server) |

```bash
uv run pytest -v                 # the default run
uv run pytest -m property -v     # or postgres, contract, e2e
```

### Parallel runs (`pytest-xdist`)

CI runs the unit, integration and security tests, and the coverage run, with `-n auto`. The
default local run stays serial. The concurrency tests run in their own serial step, because they
use real threads and are sensitive to CPU load. The opt-in suites stay serial too.

```bash
uv run pytest -n 4 -m "not concurrency and not e2e and not postgres and not contract and not property"
```

Why it is safe: every test gets its own in-memory database (or its own `tmp_path` file), and
each worker is a separate process with its own unique-data counter. Measured on 8 cores
(357 tests, without the concurrency tests): serial 12.1 s, `-n 2` 9.2 s, `-n 4` 7.5 s,
`-n auto` 8.2 s. Coverage is 98.34% both ways, 10 repeated runs and 5 random orders
(`pytest-randomly`) all passed. Do not combine `-n` with `mutmut`.

### Allure report

Every CI job writes its results with `--alluredir=allure-results` (`allure-pytest`) and uploads
them as an artifact. The `report` job merges the results of all jobs, builds one
[Allure](https://allurereport.org/) report and keeps it in two places:
- On every run: the **`allure-report` artifact** of the workflow run, and a short pass/fail table
  in the run summary.
- On every push to `main`: **GitHub Pages**, at
  <https://matyusmilan.github.io/library_rest_api/>. The report keeps the history of earlier runs,
  so the trend graph and the "new failures" view work. Enable it once under *Settings, Pages,
  Deploy from a branch, `gh-pages`*.

What the report shows beyond a plain pass/fail list:

| Tab | Content |
|---|---|
| Overview | Totals, the share of each result, the trend over runs, the environment (Python, databases, commit) |
| Behaviors | One epic (`Library API`) and one feature per test level (Unit, Integration, Security, Concurrency, Property, Contract, E2e), set in `tests/conftest.py` |
| Suites | The same tests by package and module |
| Categories | Failures sorted into product defects, server errors, test defects and skipped (`.github/allure/categories.json`) |
| Graphs, Timeline | Duration per test and a parallel-run timeline |

Tests that run on both databases show up once per suite, and the `postgres` tag separates the
PostgreSQL run. The coverage run is deliberately not in the report: it repeats the unit,
integration and security tests, and would count them twice.

To build the report locally (needs Java and the [Allure command line](https://allurereport.org/docs/install/)):

```bash
uv run pytest --alluredir=allure-results
allure serve allure-results
```

---

## Test infrastructure

The integration tests do not call `client.post("/books/", ...)` themselves. They go through a
small layer in `tests/support/`, so a test reads as the behaviour it checks and the URLs live in
one file. Nothing in `tests/support/` imports from `app`, so the same layer can later drive a
real server over HTTP.

| Piece | What it is for |
|---|---|
| `BookClient`, `BorrowerClient` (`clients.py`) | One class per resource, one method per endpoint (`create_book`, `borrow_book`, `list_loans`…). Each returns the **raw response**, so a test about a `409` can still look at the status and the body. |
| `book_payload()`, `borrower_payload()` (`builders.py`) | A valid request body with a **unique ISBN and e-mail** from a counter, and any field overridable: `book_payload(total_copies=3)`. Tests never number their own data. |
| `assert_problem(response, 404, "book-not-found")` (`problems.py`) | Checks the status, the `application/problem+json` content type and the `type`, and returns the body. |
| `book_client`, `borrower_client` (fixtures) | The clients, wired to the test application. |
| `make_book`, `make_borrower` (fixtures) | **Arrange** steps: create a record and assert it worked. |
| `lend`, `give_back` (fixtures) | **Arrange** steps: borrow or return a copy and assert it worked. |

Three rules keep the tests honest:
1. **Arrange with fixtures, act with the clients.** The behaviour under test is called through a
   client method, and the *test* asserts on the response. Only the arrange fixtures assert, and
   only that the setup worked, so a broken setup fails loudly instead of confusing the test.
2. **Wire-level tests use the raw client.** Malformed JSON, a missing `Content-Type` or an
   unknown route need requests the clients cannot send, so those tests call the raw `client`
   (reachable as `book_client.http`) on purpose.
3. **The support layer is tested too** (`tests/unit/test_support.py`): every client method is
   checked against the request it must send, so a typo in a URL fails one clear test instead of
   dozens of confusing ones.

### Mutation testing

Coverage tells which code the tests *run*, not whether they would *notice* a bug.
[mutmut](https://github.com/boxed/mutmut) answers that. It changes the application code in small
ways, one change at a time (a condition is dropped, a number becomes another number, a value
becomes `None`), and runs the tests that cover the changed function. A mutant is **killed** when
a test fails. It **survives** when every test still passes, which means the tests would not catch
that bug.

```bash
uv run mutmut run               # about 2-3 minutes; creates the ignored mutants/ folder
uv run mutmut results           # lists the mutants that survived
uv run mutmut show <name>       # shows the change a surviving mutant made
```

A survivor is either a **gap in the tests**, fixed by writing a test, or an **equivalent mutant**:
a change that does not alter the behaviour (for example `db.query(None)`, where SQLAlchemy finds
the table from the filter anyway). Equivalent mutants are marked in the code with
`# pragma: no mutate` and the reason. mutmut changes code inside functions only, so module-level
definitions need their own tests (this is why the counter is built in `create_borrowed_counter`).

**Current score: 578 of 578 mutants killed (100%).**

| Run | Mutants | Killed | Survived |
|---|---|---|---|
| First run, before any change | 510 | 426 | 82 |
| After the new tests and the equivalent-mutant marks | 483 | 482 | 1 |
| After the health endpoints, the telemetry shutdown and the `create_app` tests | 496 | 496 | 0 |
| Code added since then, measured again: 9 survived and 44 had no test | 580 | 527 | 9 (and 44 without tests) |
| After the delete guard, link, session factory and connection tests | 578 | 578 | 0 |

What the first run found, and how each group was settled:

| Survivors | Verdict | Settled by |
|---|---|---|
| A delete, a stock resize or a return without its `WHERE id = ...` | **Gap**: it would change *every* book, borrower or loan, and no test checked that the others stay as they were | Tests that create a second record and check it is untouched |
| The span name and attributes, and the counter's name, unit, description and step | **Gap**: the README promises them, no test pinned them | `test_telemetry.py`, reading spans and metrics back from in-memory recorders |
| The ids and the wording in error details | **Gap** | One test per domain error, comparing the whole `detail` |
| Spaces in an ISBN, the ISBN error message | **Gap** | Two tests |
| The OpenAPI title, description and version | **Gap** | `test_openapi.py`, which also pins the exact list of endpoints |
| `synchronize_session=None` instead of `False` (5) | **Equivalent**: SQLAlchemy treats `None` as `False` | `# pragma: no mutate` |
| `db.query(None)` with a filter (2), `join(Loan, None)` | **Equivalent**: SQLAlchemy finds the table, and the single foreign key gives the same join | `# pragma: no mutate` |
| `order_by(None)` in the two list functions | **Equivalent on SQLite only**: a full scan returns rowid order anyway, so no test can see it here. It is still needed on other databases, see `ROADMAP.md` | `# pragma: no mutate`, with a comment |
| The metric name upper-cased, `version` removed, `timezone=False` | **Equivalent**: OpenTelemetry lower-cases names, `0.1.0` is FastAPI's default, SQLite stores no zone | `# pragma: no mutate`; each was checked by running the change |

**The last survivor** was the default `configure_telemetry=True` of `create_app`, together with two mutants of its `if`. Every test passes `False` on purpose, because the console exporters must not run in tests. Two tests in `test_telemetry.py` now patch `configure_otel` and check that `create_app()` calls it by default and keeps its shutdown function, and that `configure_telemetry=False` does not call it. The real function is covered by the end-to-end suite, which mutmut does not run.

**The score had gone stale.** Measured again after the project had grown (links, the session factory,
more services), the documented 496 of 496 no longer held: 9 mutants survived and 44 had no test at
all. This is the argument for running mutation testing on a schedule instead of by agreement.

| Survivors | Verdict | Settled by |
|---|---|---|
| `autoflush` of the session factory removed, `True` or `None` (4) | **Gap**: nothing depended on it | `test_session_factory_does_not_flush_pending_objects_before_a_query`, which also checks `autoflush is False` |
| `autocommit=False` of the session factory (2) | **Removed**: it is the default, so the argument did nothing | The argument was deleted from `create_session_factory` |
| The `NOT EXISTS` of `delete_book` and `delete_borrower` (2) | **Gap**: the foreign key stopped the delete as well, so the conditional `DELETE` could not be told apart from it | `test_delete_guard.py` switches the foreign key off (SQLite) and checks that the record stays |
| The book or borrower id in the error raised on a foreign key failure (2) | **Gap** | The two unit tests now compare the whole error message |
| The OpenAPI link helpers (44 without a test) and `_connect_args` (8) | **No test mapped**: they run when the module is imported, before any test, so mutmut cannot say which test covers them | `test_links.py` and `test_database.py` call the helpers directly. `test_openapi.py` checks the published links |

**Three things to know when running it:**
- mutmut remembers which tests cover which function. After moving lines around, delete the
  `mutants/` folder before running, otherwise mutants may be checked against a stale, too short
  list of tests and survive for no reason. This happened once while adding the marks: three
  mutants "survived", and running the suite by hand with the mutant switched on killed them.
- mutmut runs pytest more than once in one process, so a test must not assume it is the first
  to set up global state. The telemetry tests attach to whatever tracer provider is active
  instead of installing their own.

- mutmut does not run the end-to-end tests: the default `-m 'not e2e'` in `pyproject.toml` keeps them out. Code that only a real server exercises, such as `configure_otel`, therefore cannot be checked by them. Give such code a unit or integration test that patches the part that cannot run in-process, as `test_create_app_configures_telemetry_by_default_and_keeps_its_shutdown_function` does.
---

## Unit Tests — Service Layer

These tests target the business logic in `app/services/` in isolation. Services raise
domain exceptions (`app/exceptions.py`); the HTTP status mapping is covered by the
integration tests.
The database session is replaced with a `MagicMock(spec=Session)`, so no
real database or network is involved. They are fast and deterministic.

### Book Service (`tests/unit/test_book_service.py`)

| Test | What it verifies |
|---|---|
| `test_list_books_returns_the_requested_page` | Orders by ID and applies the given `limit` and `offset` |
| `test_list_books_empty` | Returns an empty list when no books exist |
| `test_list_available_books_filters_on_available_copies` | Applies the `available_copies > 0` filter before paging |
| `test_get_book_returns_the_book` | Returns the book with the given ID |
| `test_get_book_not_found_raises_not_found` | Raises `BookNotFoundError` when the book ID does not exist |
| `test_create_book_success` | Adds a book and calls `add`, `commit`, `refresh` |
| `test_create_book_makes_all_copies_available` | A new book starts with `available_copies == total_copies` |
| `test_create_book_duplicate_isbn_raises_conflict` | Raises `DuplicateIsbnError` if the ISBN already exists |
| `test_update_book_changes_only_the_sent_fields` | Unsent fields stay; the stock is not touched |
| `test_update_book_isbn_owned_by_another_book_raises_conflict` | Raises `DuplicateIsbnError`, no commit |
| `test_update_book_free_isbn_is_applied` | An unused ISBN is written |
| `test_update_book_total_copies_runs_one_conditional_update` | Resizing is a single conditional `UPDATE` |
| `test_update_book_total_copies_below_loans_raises_conflict_and_rolls_back` | Raises `TotalCopiesBelowLoansError` and discards the other pending changes too |
| `test_update_book_not_found_raises_not_found` | Raises `BookNotFoundError` |
| `test_delete_book_removes_history_then_book_and_commits` | Deletes returned loans, then the book, one commit |
| `test_delete_book_with_copies_on_loan_raises_conflict_and_rolls_back` | Raises `BookHasActiveLoansError` and undoes the history delete |
| `test_delete_book_not_found_raises_not_found` | Raises `BookNotFoundError`, nothing is executed |

### Borrower Service (`tests/unit/test_borrower_service.py`)

| Test | What it verifies |
|---|---|
| `test_create_borrower_success` | Adds a borrower and calls `add`, `commit` |
| `test_create_borrower_duplicate_email_raises_conflict` | Raises `DuplicateEmailError` if the email already exists |
| `test_list_borrowers_returns_the_requested_page` | Orders by ID and applies the given `limit` and `offset` |
| `test_get_borrower_success` | Returns the correct borrower by ID |
| `test_get_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError` when the borrower ID does not exist |
| `test_update_borrower_changes_only_the_sent_fields` | Unsent fields stay |
| `test_update_borrower_email_owned_by_another_raises_conflict` | Raises `DuplicateEmailError`, no commit |
| `test_update_borrower_free_email_is_applied` | An unused email is written |
| `test_update_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError` |
| `test_delete_borrower_removes_history_then_borrower_and_commits` | Deletes returned loans, then the borrower, one commit |
| `test_delete_borrower_holding_a_book_raises_conflict_and_rolls_back` | Raises `BorrowerHasActiveLoansError` and undoes the history delete |
| `test_delete_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError`, nothing is executed |

### PATCH bodies (`tests/unit/test_patch_schemas.py`)

| Test | What it verifies |
|---|---|
| `test_book_update_accepts_a_single_field` | One field is enough, and only it is reported as set |
| `test_book_update_rejects_an_empty_body` / `test_borrower_update_rejects_an_empty_body` | `{}` is rejected: at least one field is required |
| `test_book_update_rejects_a_null_field` / `test_borrower_update_rejects_a_null_field` | A sent `null` is rejected for every field (it would be ambiguous) |
| `test_book_update_applies_the_same_field_rules_as_create` / `test_borrower_update_applies_the_same_field_rules_as_create` | Invalid ISBN, name or email, and out-of-range `total_copies` are rejected as on create |

### Borrower e-mail (`tests/unit/test_borrower_schemas.py`)

The e-mail rule is one pattern (`EMAIL_PATTERN`) that the API enforces and OpenAPI documents. It
replaces `EmailStr`: Schemathesis found that a schema-valid address such as `0@0.test` was refused
because `email-validator` rejects reserved domains, so the API was stricter than its own document.
A negative lookahead could express that exclusion, but it cannot be generated from and the Rust
regex engine of pydantic does not support it, so the rule is a plain pattern.

| Test | What it verifies |
|---|---|
| `test_email_in_the_documented_form_is_accepted` (7 cases) | Plain, dotted, `+ _ % -` in the local part, the reserved `.test` and `.invalid` TLDs, a hyphen inside a label, a 63-character label |
| `test_email_outside_the_documented_form_is_rejected` (20 cases) | No `@`, no domain or local part, no dot or a one-letter or numeric TLD, spaces, leading, trailing and double dots, hyphen at the edge of a label, an empty or 64-character label, two `@`, non-ASCII, a trailing newline, 255 characters |
| `test_email_of_254_characters_is_accepted` | The upper length boundary |
| `test_domain_is_lower_cased_and_local_part_keeps_its_case` | `Alice.Smith@EXAMPLE.Com` is stored as `Alice.Smith@example.com` |
| `test_update_lower_cases_the_domain_too` / `test_update_rejects_an_email_outside_the_documented_form` | `PATCH` follows the same rule as create |
| `test_every_address_the_pattern_describes_is_accepted` | Hypothesis generates addresses from the pattern itself: all must be accepted. The documentation and the behaviour cannot drift apart |

### Loan Service (`tests/unit/test_loan_service.py`)

The borrow and return rules. Atomicity under concurrent requests is covered by the
concurrency tests, not here.

| Test | What it verifies |
|---|---|
| `test_borrow_book_success_opens_loan_and_commits` | Inserts a `Loan` for the book and borrower, commits once, increments the OTel counter |
| `test_borrow_book_not_found_raises_not_found` | Raises `BookNotFoundError`; nothing is written |
| `test_borrow_book_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError`; nothing is written |
| `test_borrow_book_borrower_already_holds_copy_raises_conflict` | Raises `AlreadyBorrowedByBorrowerError` on a duplicate active loan, rolls back, takes no copy |
| `test_borrow_book_no_copies_left_raises_conflict_and_rolls_back` | Raises `NoCopiesAvailableError`, rolls back the loan insert, does not commit or count |
| `test_return_book_success_closes_loan_and_restores_copy` | Closes the loan and increments the available copies in one commit |
| `test_return_book_without_active_loan_raises_not_found` | Raises `LoanNotFoundError`; the copies are not incremented |
| `test_return_book_book_not_found_raises_not_found` | Raises `BookNotFoundError` |
| `test_return_book_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError` |
| `test_borrow_book_deleted_while_borrowing_raises_not_found` | The loan insert hits the foreign key because the book or borrower was just deleted: reports `BookNotFoundError` or `BorrowerNotFoundError`, not a false "already borrowed" conflict |
| `test_get_borrowed_books_returns_books_from_active_loans` | Returns the books of the borrower's active loans |
| `test_get_borrowed_books_empty` | Returns an empty list when the borrower has no active loans |
| `test_get_borrowed_books_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError` when the borrower ID does not exist |
| `test_list_borrower_loans_returns_the_requested_page_newest_first` | Filters by borrower, orders by descending ID, applies `limit` and `offset` |
| `test_list_borrower_loans_borrower_not_found_raises_not_found` | Raises `BorrowerNotFoundError` when the borrower ID does not exist |

### Model types (`tests/unit/test_models_types.py`)

`UTCDateTime` keeps loan timestamps timezone-aware UTC. SQLite stores no time zone and would
otherwise return them naive, so the API would show an ambiguous time.

| Test | What it verifies |
|---|---|
| `test_bind_converts_an_aware_value_to_utc` | A value with another offset is stored as UTC |
| `test_bind_rejects_a_naive_value` | A naive datetime is rejected instead of guessed |
| `test_result_marks_a_naive_value_as_utc` | SQLite's naive result is read back as UTC |
| `test_result_converts_an_aware_value_to_utc` | A database with real zones (for example PostgreSQL) is normalised to UTC |
| `test_none_passes_through_both_ways` | `NULL` stays `None` (an active loan has no `returned_at`) |

### Health Service (`tests/unit/test_health_service.py`)
| Test | What it verifies |
|---|---|
| `test_check_database_runs_a_trivial_query` | Runs `SELECT 1` on the session |
| `test_check_database_lets_a_database_error_through` | A `SQLAlchemyError` is not swallowed; the router turns it into a 503 |


### Database Dependency (`tests/unit/test_database.py`)

`get_db` takes the session factory from the running app; these tests call it with a stand-in request.

| Test | What it verifies |
|---|---|
| `test_get_db_yields_session_and_closes_it` | Yields a session and closes it when the request finishes |
| `test_get_db_closes_session_when_request_fails` | Closes the session even when the request raises |
| `test_database_url_defaults_to_the_local_sqlite_file` | Without `LIBRARY_DATABASE_URL` the URL is `sqlite:///./library.db` |
| `test_database_url_is_read_from_the_environment` | `LIBRARY_DATABASE_URL` overrides the default |
| `test_session_factory_binds_sessions_to_the_given_engine` | The sessions it creates use the engine it was given |
| `test_session_factory_does_not_flush_pending_objects_before_a_query` | `autoflush` is off: a query does not flush a pending object, the services decide when to write |
| `test_sqlite_connections_may_be_used_from_other_threads` (3 URLs) | SQLite URLs get `check_same_thread=False`, because FastAPI uses worker threads |
| `test_other_databases_get_no_sqlite_connect_arguments` (2 URLs) | PostgreSQL and other URLs get no SQLite arguments |

### Test infrastructure (`tests/unit/test_support.py`)

| Test | What it verifies |
|---|---|
| `test_isbn13_matches_a_known_real_isbn` | The generator reproduces the real ISBN-13 of Clean Code, so the check digit is right |
| `test_generated_isbns_are_well_formed_and_unique` | 1000 ISBNs: 13 digits, `978` prefix, no duplicate |
| `test_generated_emails_are_unique` | 1000 e-mails, no duplicate |
| `test_book_payload_has_no_copy_count_so_the_api_default_applies` | `total_copies` is left out unless asked for |
| `test_payload_overrides_win_and_unrelated_fields_stay` | An override replaces its field and nothing else |
| `test_every_payload_gets_a_fresh_isbn_and_email` | Two payloads never share an ISBN or an e-mail |
| `test_client_method_sends_the_documented_request` (17 cases) | Every client method sends the right verb, path, query string and JSON body. Collection URLs end with a slash, because without it the server answers `307` |
| `test_the_wrapped_http_client_stays_reachable_for_wire_level_tests` | `.http` is the client that was passed in |
| `test_assert_problem_returns_the_body_when_everything_matches` | Returns the parsed body |
| `test_assert_problem_accepts_a_missing_type_check` | The `type` check is optional |
| `test_assert_problem_fails_on_a_mismatch` (3 cases) | A wrong status, a wrong content type and a wrong `type` each fail |

---

## Integration Tests — API Endpoints

These tests exercise the full HTTP stack (router → service → SQLAlchemy → SQLite)
using FastAPI's `TestClient` backed by a fresh in-memory SQLite database per test.

### Books API (`tests/integration/test_books_api.py`)

| Test | Endpoint | Expected | What it verifies |
|---|---|---|---|
| `test_list_books_empty` | `GET /books/` | 200 `[]` | Empty list on fresh database |
| `test_list_books_returns_added_books` | `GET /books/` | 200 `[…]` | Returns all added books |
| `test_create_book_returns_201_with_book` | `POST /books/` | 201 | Response body contains correct fields |
| `test_book_response_exposes_copy_counts_not_a_borrowed_flag` | `POST /books/` | 201 | Response has exactly `id`, `title`, `author`, `isbn`, `total_copies`, `available_copies` |
| `test_create_book_defaults_to_single_available_copy` | `POST /books/` | 201 | Omitted `total_copies` means one copy, available |
| `test_create_book_with_multiple_copies_makes_all_available` | `POST /books/` | 201 | `total_copies: 5` gives `available_copies: 5` |
| `test_create_book_sets_location_header_to_the_new_book` | `POST /books/` | 201 | `Location` is `/books/{id}` and resolves to the created book |
| `test_create_book_duplicate_isbn_returns_409` | `POST /books/` | 409 | Duplicate ISBN rejected |
| `test_get_book_returns_the_book` | `GET /books/{id}` | 200 | Returns the same body the create call returned |
| `test_get_book_not_found_returns_404` | `GET /books/{id}` | 404 | Non-existent ID rejected |
| `test_create_book_missing_field_returns_422` | `POST /books/` | 422 | Missing required field rejected |
| `test_borrow_book_success` | `POST /books/{id}/borrow` | 200 | Single-copy book ends with `available_copies == 0` |
| `test_borrow_book_not_found_returns_404` | `POST /books/{id}/borrow` | 404 | Non-existent book ID rejected |
| `test_borrow_book_twice_by_same_borrower_returns_409` | `POST /books/{id}/borrow` | 409 | Same borrower cannot borrow the same title twice |
| `test_borrow_book_borrower_not_found_returns_404` | `POST /books/{id}/borrow` | 404 | Non-existent borrower ID rejected |

### Borrowers API (`tests/integration/test_borrowers_api.py`)

| Test | Endpoint | Expected | What it verifies |
|---|---|---|---|
| `test_create_borrower_returns_201_with_borrower` | `POST /borrowers/` | 201 | Response body contains correct fields |
| `test_create_borrower_sets_location_header_to_the_new_borrower` | `POST /borrowers/` | 201 | `Location` is `/borrowers/{id}` and resolves to the created borrower |
| `test_create_borrower_duplicate_email_returns_409` | `POST /borrowers/` | 409 | Duplicate email rejected |
| `test_create_borrower_duplicate_email_differing_only_in_domain_case_returns_409` | `POST /borrowers/` | 409 | The domain is case-insensitive, so `Pat@X.com` and `Pat@x.com` are one address |
| `test_create_borrower_stores_the_domain_in_lower_case` | `POST /borrowers/` | 201 | The stored e-mail has a lower-case domain |
| `test_update_borrower_email_duplicate_differing_only_in_domain_case_returns_409` | `PATCH /borrowers/{id}` | 409 | The same rule on update |
| `test_create_borrower_invalid_email_returns_422` | `POST /borrowers/` | 422 | Malformed email rejected |
| `test_create_borrower_missing_name_returns_422` | `POST /borrowers/` | 422 | Missing required field rejected |
| `test_get_borrower_success` | `GET /borrowers/{id}` | 200 | Returns correct borrower |
| `test_get_borrower_not_found_returns_404` | `GET /borrowers/{id}` | 404 | Non-existent ID returns 404 |
| `test_get_borrowed_books_empty` | `GET /borrowers/{id}/books` | 200 `[]` | Empty list when no books borrowed |
| `test_get_borrowed_books_returns_borrowed_book` | `GET /borrowers/{id}/books` | 200 `[…]` | Returns the borrowed book with correct fields |
| `test_get_borrowed_books_borrower_not_found_returns_404` | `GET /borrowers/{id}/books` | 404 | Non-existent borrower returns 404 |

### Listing and pagination (`tests/integration/test_listing_api.py`)

`GET /books/` returns every book. `GET /books/available` returns only books with at least
one copy left. All list endpoints share `limit` (1-100, default 50) and `offset`, and order by ID.

| Test | Endpoint | What it verifies |
|---|---|---|
| `test_books_lists_every_book_including_fully_borrowed_ones` | `/books/` | Books with no copy left are still listed |
| `test_available_excludes_books_with_no_copy_left` | `/books/available` | Fully borrowed books are left out |
| `test_available_includes_a_book_with_some_copies_still_free` | `/books/available` | 2 copies, 1 borrowed: still listed |
| `test_returned_book_is_available_again` | `/books/available` | A return puts the book back on the list |
| `test_available_is_empty_on_a_fresh_library` | `/books/available` | Empty list, not an error |
| `test_limit_and_offset_select_a_page_in_id_order` | both book lists | Pages follow ID order and do not overlap |
| `test_offset_past_the_end_returns_an_empty_page` | both book lists | Empty list, not an error |
| `test_default_page_size_is_50` | `/books/` | 51 books yield 50 items |
| `test_limit_of_100_is_accepted` | `/books/` | Upper boundary of `limit` |
| `test_invalid_pagination_returns_422` | both book lists | `limit` 0, 101, `abc` and `offset` -1, `x` rejected |
| `test_borrowers_list_is_empty_on_a_fresh_library` | `/borrowers/` | Empty list |
| `test_borrowers_list_returns_everyone_in_id_order` | `/borrowers/` | All borrowers, ordered by ID |
| `test_borrowers_limit_and_offset_select_a_page` | `/borrowers/` | Paging works |
| `test_borrowers_default_page_size_is_50` | `/borrowers/` | 51 borrowers yield 50 items |
| `test_borrowers_invalid_pagination_returns_422` | `/borrowers/` | Same invalid values rejected |
| `test_loan_history_is_empty_for_a_borrower_who_never_borrowed` | `/borrowers/{id}/loans` | Empty list |
| `test_loan_history_of_an_unknown_borrower_returns_404` | `/borrowers/{id}/loans` | Non-existent borrower |
| `test_active_loan_has_no_return_time` | `/borrowers/{id}/loans` | Exactly `id`, `book_id`, `borrower_id`, `borrowed_at`, `returned_at`; `returned_at` is `null` |
| `test_returned_loan_stays_in_the_history_with_its_return_time` | `/borrowers/{id}/loans` | A return sets `returned_at`; the loan leaves `/borrowers/{id}/books` but stays here |
| `test_loan_history_is_newest_first_and_keeps_repeat_loans_of_one_book` | `/borrowers/{id}/loans` | Descending ID order; the same title borrowed twice appears twice |
| `test_loan_history_lists_only_that_borrowers_loans` | `/borrowers/{id}/loans` | Other borrowers' loans are not included |
| `test_loan_timestamps_are_utc_and_ordered` | `/borrowers/{id}/loans` | Both timestamps carry a UTC offset, `borrowed_at <= returned_at <= now` |
| `test_deleting_a_book_removes_its_loans_from_the_history` | `/borrowers/{id}/loans` | The documented rule: a deleted book's loan history goes with it |
| `test_loan_history_limit_and_offset_page_through_newest_first` | `/borrowers/{id}/loans` | Pages follow newest-first order; an offset past the end is empty |
| `test_loan_history_default_page_size_is_50` | `/borrowers/{id}/loans` | 51 loans yield 50 items |
| `test_loan_history_invalid_pagination_returns_422` | `/borrowers/{id}/loans` | Same invalid values rejected |

### Error format (`tests/integration/test_error_format.py`)

Every error is an RFC 9457 problem document (`application/problem+json`) with `type`, `title`,
`status`, `detail` and `instance`. Validation errors add `errors`.

| Test | Trigger | What it verifies |
|---|---|---|
| `test_not_found_is_a_problem_document` | `GET /books/9999` | The whole body: `type` `urn:library:problem:book-not-found`, `title`, `status`, `detail`, `instance` |
| `test_conflict_is_a_problem_document` | duplicate ISBN | `409`, type `duplicate-isbn`, title `Duplicate ISBN` (acronym restored), `instance` is the request path |
| `test_conflicts_of_one_status_have_distinct_types` | no copy left / already holds one | Two `409`s are told apart by `type`, not by parsing `detail` |
| `test_validation_error_is_a_problem_document_with_errors` | `POST /books/ {}` | `422`, `detail` is a string, `errors` lists the missing fields |
| `test_validation_errors_carry_only_location_message_and_type` | 300-character title | Each error has only `loc`, `msg`, `type`, and the rejected input is not echoed back |
| `test_malformed_json_is_a_problem_document` | unclosed JSON | `422` problem document |
| `test_invalid_query_parameter_is_a_problem_document` | `?limit=0` | `loc` is `["query", "limit"]` |
| `test_unknown_route_is_a_problem_document` | `GET /nope` | `404`, `type` `about:blank`, `title` `Not Found` |
| `test_method_not_allowed_keeps_the_allow_header` | `DELETE /borrowers/` | `405` problem document, and the `Allow` header is kept |
| `test_writing_to_the_available_list_is_405_not_a_book_id_error` | `PATCH` and `DELETE /books/available` | `405`, `Allow: GET`, not the `422` of the `/{book_id}` route |
| `test_requests_use_the_engine_given_to_create_app` (`test_app_engine.py`) | `create_app(db_engine=...)` with no `get_db` override, then `POST /books/` | The row lands in that engine |
| `test_unexpected_error_is_a_generic_problem_document` | the session dependency raises | `500`, generic `detail`, the exception text is not exposed |
| `test_status_member_matches_the_http_status` | four different errors | `status` in the body equals the HTTP status |
| `test_openapi_documents_the_validation_problem_not_the_old_default` | `GET /openapi.json` | The `422` response is documented as `application/problem+json` only |
| `test_non_standard_status_code_still_gets_a_problem_document` | `HTTPException(499)` | A code with no standard reason phrase gets the title `Error` |
| `test_borrower_not_found_detail_names_the_borrower` | `GET /borrowers/9999` | The `detail` names the missing borrower |
| `test_loan_not_found_detail_names_the_book_and_the_borrower` | return without a loan | The `detail` names both |
| `test_duplicate_email_detail_names_the_email` | duplicate e-mail | The `detail` names the e-mail |
| `test_no_copies_detail_names_the_book` | no copy left | The `detail` names the book |
| `test_already_borrowed_detail_names_the_book_and_the_borrower` | second borrow of one title | The `detail` names both |
| `test_total_copies_below_loans_detail_names_the_book_and_the_loan_count` | resize below the loans | The `detail` names the book and how many copies are out |
| `test_delete_book_on_loan_detail_names_the_book` | delete while on loan | The `detail` names the book |
| `test_delete_borrower_holding_a_book_detail_names_the_borrower` | delete while holding a book | The `detail` names the borrower |

### Health (`tests/integration/test_health_api.py`)
| Test | Endpoint | Expected | Why |
|---|---|---|---|
| `test_liveness_returns_ok` | `GET /health/live` | 200 | Body is `{"status": "ok"}` |
| `test_readiness_returns_ok_when_the_database_answers` | `GET /health/ready` | 200 | Body is `{"status": "ok"}` |
| `test_readiness_returns_503_problem_when_the_database_is_down` | `GET /health/ready` | 503 | Problem document, generic detail, no internal error text |
| `test_liveness_does_not_touch_the_database` | `GET /health/live` | 200 | Liveness stays up while the database is down |


### OpenAPI contract (`tests/integration/test_openapi.py`)

| Test | What it verifies |
|---|---|
| `test_openapi_lists_exactly_the_documented_endpoints` | The schema has exactly the 17 operations the README lists, no more and no fewer |
| `test_openapi_info_names_the_service` | The title and the description |
| `test_openapi_version_matches_the_project_version` | The API version equals `version` in `pyproject.toml` |
| `test_openapi_documents_the_business_errors_of_each_endpoint` | Every endpoint lists the `404` and `409` responses it can return |
| `test_openapi_documents_every_error_as_a_problem_document` | Every `4xx` and `5xx` response is `application/problem+json` |
| `test_openapi_documents_a_patch_body_as_non_null_with_at_least_one_field` | A PATCH schema has `minProperties: 1`, no `null` alternatives and `additionalProperties: false` |
| `test_openapi_documents_the_isbn_pattern` | The ISBN property carries a `pattern` |
| `test_openapi_documents_the_email_form_the_api_enforces` | The e-mail property carries the same `pattern` and `maxLength` 254 in create and update, and no `format` that would promise more |

### Telemetry (`tests/integration/test_telemetry.py`)

Spans and metrics are recorded in memory and read back, so names, attributes and values are
checked. The span recorder attaches to the active tracer provider, because a global provider can
be set only once per process and pytest may run more than once in one process.

| Test | What it verifies |
|---|---|
| `test_borrow_records_a_span_describing_the_loan` | One `book.borrow` span with exactly `book.id`, `borrower.id` and `book.title`, not marked as an error |
| `test_borrow_increments_the_counter_by_one_per_loan` | `books.borrowed_total` grows by exactly 1, under the book and borrower attributes |
| `test_the_counter_is_a_monotonic_sum_with_the_documented_name_unit_and_description` | The counter's name, unit (`1`), description, and that it only grows |
| `test_failed_borrow_marks_the_span_as_error_and_is_not_counted` | A `404` borrow: the span has an ERROR status naming `BookNotFoundError` and an `exception` event, and nothing is counted |
| `test_telemetry_is_flushed_when_the_application_shuts_down` | The lifespan calls `app.state.shutdown_telemetry` when the application stops (the real `configure_otel` is covered by the e2e tests) |

### Delete guard (`tests/integration/test_delete_guard.py`)

The conditional `DELETE ... WHERE NOT EXISTS (an active loan)` is a guard of its own. With the
foreign key on, the database would refuse the delete as well, so the two cannot be told apart.
These tests switch the foreign key off (SQLite only) and check that the conditional `DELETE`
alone keeps the record.

| Test | What it verifies |
|---|---|
| `test_delete_book_with_an_active_loan_is_refused_without_the_foreign_key` | `BookHasActiveLoansError`, and the book and its loan are still there |
| `test_delete_borrower_with_an_active_loan_is_refused_without_the_foreign_key` | `BorrowerHasActiveLoansError`, and the borrower and the loan are still there |

### OpenAPI links (`tests/unit/test_links.py` and `tests/integration/test_openapi.py`)

| Test | What it verifies |
|---|---|
| `test_book_link_passes_the_created_id_as_book_id` | The exact link a created book offers |
| `test_borrower_link_passes_the_created_id_as_borrower_id` | The exact link a created borrower offers |
| `test_borrower_in_body_link_reuses_the_book_in_the_path_and_the_borrower_in_the_body` | The link from a borrow to the matching return |
| `test_each_response_offers_the_follow_up_operations_for_its_resource` | The names of the links of each response |
| `test_openapi_links_every_follow_up_to_an_operation_that_exists` | 10 distinct operations are linked, and every one exists in the document, so a renamed route cannot leave a dangling link |
| `test_openapi_links_a_created_book_to_the_operations_that_use_its_id` / `..._a_created_borrower_...` | The published links of `POST /books/` and `POST /borrowers/` |
| `test_openapi_links_a_borrow_to_the_return_of_the_same_copy` | The whole `ReturnBook` link of `POST /books/{id}/borrow` |

### Update and delete (`tests/integration/test_update_delete_api.py`)

| Test | Endpoint | Expected | What it verifies |
|---|---|---|---|
| `test_patch_book_changes_only_the_sent_fields` | `PATCH /books/{id}` | 200 | Other fields keep their values |
| `test_patch_book_isbn_of_another_book_returns_409` | `PATCH /books/{id}` | 409 | The ISBN stays unchanged |
| `test_patch_book_with_its_own_isbn_is_not_a_conflict` | `PATCH /books/{id}` | 200 | Re-sending the current ISBN is fine |
| `test_patch_book_to_a_new_isbn` | `PATCH /books/{id}` | 200 | ISBN is replaced |
| `test_patch_book_with_an_invalid_body_returns_422` | `PATCH /books/{id}` | 422 | `{}`, `null`, empty title, bad ISBN, `total_copies` 0, 1001, `"many"` |
| `test_patch_unknown_book_returns_404` | `PATCH /books/{id}` | 404 | Non-existent ID |
| `test_patch_total_copies_up_makes_the_new_copies_available` | `PATCH /books/{id}` | 200 | 1 → 4 copies gives 4 available |
| `test_patch_total_copies_keeps_the_copies_on_loan_out_of_stock` | `PATCH /books/{id}` | 200 | 3 copies, 2 on loan: total 5 gives 3 available; total 2 gives 0 available |
| `test_patch_total_copies_below_the_loans_returns_409_and_changes_nothing` | `PATCH /books/{id}` | 409 | A title change sent together with the rejected total is rolled back |
| `test_delete_book_returns_204_and_removes_it` | `DELETE /books/{id}` | 204 | Empty body; the book disappears from `GET` and the list |
| `test_delete_unknown_book_returns_404` / `test_delete_book_twice_returns_404_the_second_time` | `DELETE /books/{id}` | 404 | Non-existent ID, repeated delete |
| `test_delete_book_with_a_copy_on_loan_returns_409_and_keeps_everything` | `DELETE /books/{id}` | 409 | The book and the borrower's loan are untouched |
| `test_delete_book_after_every_copy_is_returned_succeeds` | `DELETE /books/{id}` | 204 | The loan history goes with it (foreign keys would reject the delete otherwise) |
| `test_delete_book_leaves_other_loans_untouched` | `DELETE /books/{id}` | 204 | Loans of other books survive |
| `test_delete_book_leaves_other_books_untouched` | `DELETE /books/{id}` | 204 | Only that book is deleted, the others stay |
| `test_patch_total_copies_leaves_other_books_untouched` | `PATCH /books/{id}` | 200 | Resizing one book does not change another |
| `test_patch_borrower_changes_only_the_sent_fields` | `PATCH /borrowers/{id}` | 200 | Other fields keep their values |
| `test_patch_borrower_email_of_another_borrower_returns_409` | `PATCH /borrowers/{id}` | 409 | The email stays unchanged |
| `test_patch_borrower_with_its_own_email_is_not_a_conflict` | `PATCH /borrowers/{id}` | 200 | Re-sending the current email is fine |
| `test_patch_borrower_to_a_new_email` | `PATCH /borrowers/{id}` | 200 | Email is replaced |
| `test_patch_borrower_with_an_invalid_body_returns_422` | `PATCH /borrowers/{id}` | 422 | `{}`, `null`, empty name, malformed email |
| `test_patch_unknown_borrower_returns_404` | `PATCH /borrowers/{id}` | 404 | Non-existent ID |
| `test_delete_borrower_returns_204_and_removes_them` | `DELETE /borrowers/{id}` | 204 | Empty body; gone from `GET` and the list |
| `test_delete_unknown_borrower_returns_404` | `DELETE /borrowers/{id}` | 404 | Non-existent ID |
| `test_delete_borrower_holding_a_book_returns_409_and_keeps_the_loan` | `DELETE /borrowers/{id}` | 409 | The borrower and the lent copy are untouched |
| `test_delete_borrower_after_returning_everything_succeeds` | `DELETE /borrowers/{id}` | 204 | History goes with them; the copy count is unchanged |
| `test_delete_borrower_leaves_other_borrowers_loans_untouched` | `DELETE /borrowers/{id}` | 204 | Loans of other borrowers survive |
| `test_delete_borrower_leaves_other_borrowers_untouched` | `DELETE /borrowers/{id}` | 204 | Only that borrower is deleted, the others stay |
| `test_delete_borrower_keeps_the_loan_history_of_other_borrowers` | `DELETE /borrowers/{id}` | 204 | Only that borrower's returned loans are deleted |

### Concurrency (`tests/concurrency/test_concurrency.py`)

Every other integration test shares one in-memory connection, so a race cannot show up there.
These tests use a **file-based SQLite database or PostgreSQL, several connections and real threads**, and
repeat each scenario for many rounds. A race cannot be ruled out by a test, only caught with
high probability. To check that they do catch one, the conditional `UPDATE` in `borrow_book`
was temporarily replaced with a read-check-write version: 8 borrowers then got 3 copies and the
tests failed. The tests were stable over 8 consecutive runs, with no `database is locked` errors.

| Test | What it verifies |
|---|---|
| `test_concurrent_borrows_never_hand_out_more_copies_than_exist` | 8 borrowers race for 3 copies: exactly 3 get `200`, 5 get `409`, `available_copies` ends at 0 |
| `test_the_same_borrower_racing_with_themselves_gets_one_copy` | 4 simultaneous borrows by one borrower: one `200`, three `409` (only the partial unique index stops this) |
| `test_concurrent_returns_of_one_loan_free_exactly_one_copy` | 4 simultaneous returns: one `200`, three `404`, and the copy count does not go above the real total |
| `test_delete_racing_with_a_borrow_has_only_two_valid_outcomes` | `DELETE` against a borrow of the same book gives `(204, 404)` or `(409, 200)`, never a false "already borrowed" |
| `test_resizing_during_borrows_keeps_the_copy_counts_consistent` | `PATCH total_copies` against 8 borrows: no `5xx`, `available == total - active loans`, never negative |

### Lending: copies, borrow and return (`tests/integration/test_lending_api.py`)

Business rules these tests pin down (see the README for the rationale):
a title has interchangeable copies, a borrower holds **at most one copy of a title**
at a time, a return frees exactly one copy, and
`available_copies == total_copies − active loans` always holds.

| Test | Expected | What it verifies |
|---|---|---|
| `test_each_borrow_takes_one_copy` | 200, 200 | 3 copies: two borrowers leave 1 available |
| `test_borrow_returns_409_when_all_copies_are_out` | 409 | The borrower who misses out gets no loan and no copy is taken |
| `test_borrower_cannot_hold_two_copies_of_the_same_title` | 409 | Second borrow by the same borrower rejected, no copy consumed |
| `test_borrower_can_hold_different_titles_at_once` | 200, 200 | The rule is per title, not per borrower |
| `test_return_makes_the_copy_available_again` | 200 | `available_copies` restored; the borrower's list is empty |
| `test_borrower_can_borrow_again_after_returning` | 200 | A returned loan no longer blocks a new one |
| `test_returned_copy_can_be_borrowed_by_someone_else` | 409 → 200 | A waiting borrower succeeds after the return |
| `test_return_without_an_active_loan_returns_404` | 404 | Nothing to return; copies unchanged |
| `test_repeated_return_returns_404_and_does_not_inflate_copies` | 404 | A second return cannot push `available_copies` above the real number |
| `test_return_of_unknown_book_returns_404` | 404 | Non-existent book ID |
| `test_return_by_unknown_borrower_returns_404` | 404 | Non-existent borrower ID |
| `test_returning_one_title_keeps_the_borrowers_other_loans` | 200 | A borrower holding two titles returns one: only that loan closes and only that copy comes back |
| `test_available_copies_equals_total_minus_active_loans` | – | Invariant after several borrows and one return, checked through the API only |

### Database constraints (`tests/integration/test_db_constraints.py`)

These talk to a real database directly, on SQLite and on PostgreSQL (see "PostgreSQL" below).
The service layer relies on them as the last line of defence under concurrent requests.

| Test | What it verifies |
|---|---|
| `test_available_copies_outside_zero_to_total_is_rejected` | CHECK rejects `available > total` and `available < 0` |
| `test_available_copies_within_zero_to_total_is_accepted` | CHECK accepts the boundaries (0, total, 1 of 1) |
| `test_second_active_loan_for_same_book_and_borrower_is_rejected` | Partial unique index: one active loan per borrower and title |
| `test_different_borrowers_may_hold_the_same_book` | The index does not block other borrowers |
| `test_same_borrower_may_hold_different_books` | The index does not block other titles |
| `test_borrower_may_borrow_again_once_the_previous_loan_is_returned` | Returned loans are outside the index |
| `test_loan_must_reference_an_existing_book_and_borrower` | Foreign keys are enforced: an unknown book or borrower is rejected (`PRAGMA foreign_keys=ON` is set in `app/database.py`) |

---

## PostgreSQL

SQLite is fast, but it is not PostgreSQL, and the difference matters most for transactions and
concurrency. The fixture `database_engine` (`tests/conftest.py`) runs a test on **both**
databases, so the same code produces both results and no test is copied. Modules opt in by
overriding `client` with `backend_client`: `test_concurrency.py`, `test_listing_api.py`,
`test_transactions.py`; `test_db_constraints.py` uses `database_engine` directly.

| Run | Command | Server |
|---|---|---|
| Default (SQLite only) | `uv run pytest` | none |
| PostgreSQL | `uv run pytest -m postgres` | Testcontainers starts `postgres:17` (needs Docker). If `LIBRARY_TEST_POSTGRES_URL` is set, that server is used instead; CI does this with a service container. Without either, the tests skip. |

The `postgres` tests are left out of the default run and of `mutmut`, because they are slower.
Each test drops its tables afterwards, so one server serves the whole run.

### What differs between the two databases

| Area | SQLite | PostgreSQL | Consequence |
|---|---|---|---|
| Delete racing with a borrow | Writers are serialized, so the `DELETE ... NOT EXISTS` always sees the loan | READ COMMITTED: the statement's snapshot may miss a loan committed a moment earlier, and the **foreign key** stops the delete | Found by the PostgreSQL run: it returned `500`. `delete_book` and `delete_borrower` now turn the `IntegrityError` into `409` |
| Writers | One write lock for the whole database | Row-level locks: the second `UPDATE` waits, then re-checks `WHERE` | The conditional `UPDATE` in `borrow_book` is correct on both; the borrow, return and resize race tests give the same results |
| Isolation level | Serializable in effect | READ COMMITTED by default | Under REPEATABLE READ the second writer fails with SQLSTATE 40001 instead of updating nothing (`test_isolation_levels.py`); the application has no retry |
| Failed statement | The transaction stays usable | The transaction is aborted until `rollback()` | Every error path rolls back; `test_transactions.py` proves it |
| Foreign keys | Only with `PRAGMA foreign_keys=ON` | Always on | The pragma is set in `app/database.py`, guarded to SQLite |
| Row order without `ORDER BY` | Rowid order, so a missing `ORDER BY` goes unnoticed | An updated row moves, so the order changes | `test_updated_rows_keep_their_place_in_id_order` fails on PostgreSQL only if `order_by` is removed (checked by removing it) |
| Partial unique index | `sqlite_where` | `postgresql_where` | Both dialects are set in `app/models/loan.py` |

### Tests that exist for PostgreSQL

| Test | What it verifies |
|---|---|
| `test_delete_stopped_by_an_active_loan_keeps_the_returned_history` | A `409` on `DELETE /books/{id}` rolls back the removal of the returned loans too |
| `test_borrower_delete_stopped_by_an_active_loan_keeps_the_returned_history` | Same for `DELETE /borrowers/{id}` |
| `test_second_borrow_by_the_same_borrower_changes_nothing` | The `IntegrityError` path of `borrow_book` leaves the counter and the history as they were |
| `test_borrow_of_a_fully_lent_book_changes_nothing` | A failed borrow leaves no loan row |
| `test_the_api_keeps_working_after_a_failed_insert` | A duplicate ISBN does not leave an aborted transaction behind |
| `test_updated_rows_keep_their_place_in_id_order` | Paging order survives updates to the rows |
| `test_a_book_added_between_two_pages_causes_no_duplicate_and_no_gap` | Offset paging in ID order stays stable while rows are added (the newest-first loan history does not: a new loan shifts it) |
| `test_postgresql_defaults_to_read_committed` | The assumption the borrow statement relies on |
| `test_read_committed_second_writer_rechecks_the_condition_and_updates_nothing` | The second writer waits, re-checks `available_copies > 0` and updates 0 rows |
| `test_repeatable_read_second_writer_fails_with_a_serialization_error` | What would break if the isolation level were raised |
| `test_delete_book_stopped_by_the_foreign_key_raises_conflict_and_rolls_back` (unit, also borrower) | The fix for the delete race, without a database |

---

## Security Tests — Validation

All tests in `tests/security/test_input_validation.py`.
They treat the API as a black box and verify the security contract
independently of any framework or DB internals.

### Input Boundaries — Book fields

| Test | Field | Input | Expected |
|---|---|---|---|
| `test_book_text_field_empty_string_returns_422` (`title`, `author`) | `title` or `author` | `""` | 422 |
| `test_book_text_field_at_max_length_returns_201` (`title`, `author`) | `title` or `author` | 255 chars | 201 |
| `test_book_text_field_exceeds_max_length_returns_422` (`title`, `author`) | `title` or `author` | 256 chars | 422 |
| `test_book_total_copies_within_range_returns_201` | `total_copies` | `1`, `5`, `1000` | 201, value echoed back |
| `test_book_total_copies_out_of_range_or_invalid_returns_422` | `total_copies` | `0`, `-1`, `1001`, `2.5`, `"three"`, `null` | 422 |

### Input Boundaries — Borrower fields

| Test | Field | Input | Expected |
|---|---|---|---|
| `test_borrower_name_length_boundaries` (3 cases) | `name` | `""`, 255 chars, 256 chars | 422, 201, 422 |
| `test_borrower_invalid_email_returns_422` (3 cases) | `email` | `"notanemail"`, `"bob@"`, `"   "` | 422 |

### Input Boundaries — `borrower_id` constraint (`gt=0`, borrow and return)

| Test | Input | Expected | Why |
|---|---|---|---|
| `test_borrow_borrower_id_not_positive_returns_422` (`0`, `-1`) | `0`, `-1` | 422 | Violates `gt=0` |
| `test_borrow_borrower_id_one_is_valid_gt_constraint` | `1` | 404 | Passes `gt=0`; borrower not found is a business error, not a validation error |
| `test_return_borrower_id_not_positive_returns_422` | `0`, `-1` | 422 | The return endpoint enforces the same constraint |

### Identifier bounds and PATCH bodies
| Test | Input | Expected | Why |
|---|---|---|---|
| `test_book_id_outside_the_valid_range_returns_422` / `test_borrower_id_outside_the_valid_range_returns_422` | `0`, `-1`, `2**53`, `2**63` as a path ID | 422 | IDs are `1` to `2**53 - 1`; a larger value used to make the database driver raise `OverflowError` (500) |
| `test_largest_valid_id_is_looked_up_and_not_found` | `2**53 - 1` | 404 | The upper bound itself is valid |
| `test_loan_request_borrower_id_above_the_maximum_returns_422` | `borrower_id = 2**53` | 422 | The body field has the same bound |
| `test_offset_above_the_maximum_returns_422` | `offset = 2**53` | 422 | The same overflow was possible through `offset` |
| `test_patch_book_with_an_unknown_field_returns_422` / `test_patch_borrower_with_an_unknown_field_returns_422` | A valid field plus a misspelled one | 422 | PATCH bodies forbid unknown fields; a typo no longer passes silently |

### ISBN Format Validation

The `isbn` field accepts ISBN-10 and ISBN-13 with or without hyphens.
Hyphens and spaces are stripped before matching.

| Test | Input | Expected | Why |
|---|---|---|---|
| `test_book_valid_isbn_returns_201` (7 cases) | `"0306406152"`, `"0-306-40615-2"`, `"0-306-40615-X"`, `"9780306406157"`, `"978-0-306-40615-7"`, `"978 0 306 40615 7"`, `"9790306406157"` | 201 | ISBN-10 and ISBN-13, compact or with hyphens/spaces, `X` check digit, `979` prefix |
| `test_book_invalid_isbn_returns_422` (5 cases) | `"notanisbn"`, `"ABCDEFGHIJ"`, `"12345678901"`, `"9770306406157"`, `"!@#$%^&*()"` | 422 | Random string, letters only, 11 digits, prefix `977`, special characters |
| `test_invalid_isbn_message_explains_the_accepted_formats` | `"notanisbn"` | 422 | The error message lists the accepted formats |

### SQL Injection Resistance

Every payload creates its own record (unique ISBN or e-mail), so each one really reaches the
database. Payloads tested: `' OR '1'='1`, `'; DROP TABLE books;--`,
`' UNION SELECT * FROM borrowers --`, `' OR 1=1--`, `\'; DROP TABLE books;--`

| Test | Target field | What it verifies |
|---|---|---|
| `test_sql_injection_in_book_title_does_not_crash` | `title` | None of the payloads cause a 500 |
| `test_sql_injection_in_book_title_does_not_leak_data` | `title` | Each payload is stored and read back as a literal string, the seeded book is untouched, and the list holds exactly the seeded and the injected books |
| `test_sql_injection_in_book_author_does_not_crash` | `author` | None of the payloads cause a 500 |
| `test_sql_injection_in_borrower_name_does_not_crash` | `name` | None of the payloads cause a 500 |
| `test_sql_injection_in_borrower_email_does_not_crash` | `email` | `EmailStr` rejects the payloads with 422, never 500 |
| `test_sql_injection_in_borrow_endpoint_does_not_crash` | `borrower_id` (int) | String payload rejected with 422 by Pydantic, never 500 |

### HTTP Robustness

| Test | Input | Expected | Why |
|---|---|---|---|
| `test_missing_content_type_returns_422` | No `Content-Type` header | 422 | FastAPI cannot parse the body |
| `test_wrong_content_type_returns_422` | `Content-Type: text/plain` | 422 | FastAPI expects `application/json` |
| `test_unparseable_json_body_returns_422` (3 cases) | `{"title":"X"`, `"not json at all"`, `""` | 422 | JSON parse error, or required fields missing |
| `test_duplicate_json_key_last_value_wins` | `{"title":"first","title":"last",…}` | 201, `title == "last"` | RFC 8259 undefined behaviour — Python keeps the last value; documented as an explicit contract |

---
## Property-Based Tests — Hypothesis

`tests/property/test_lending_properties.py`, run with `uv run pytest -m property` (about 40 seconds;
the default `pytest` run skips it, and so does `mutmut`). A [Hypothesis](https://hypothesis.readthedocs.io)
state machine generates sequences of up to 25 operations against the real API (in-memory SQLite).
A small model of the expected state runs alongside. Before each operation the test predicts the
status from the model, and after each step the whole API state must equal the model. A failing
sequence is shrunk to the shortest one that still fails. The run is deterministic
(`derandomize=True`, 40 sequences). It starts with two borrowers and a title of two copies, and
picks existing records three times as often as deleted ones, so most steps do something and the
`404` paths are still visited. `--hypothesis-show-statistics` lists how often each operation and
status occurred.

Operations: create a book, create a borrower, borrow, return, resize a book (always together with a
`title` change, around the number of loans), delete a book, delete a borrower.

| Property | Where it is checked |
|---|---|
| `available_copies` is never negative and never above `total_copies` | `books_match_the_model` |
| Active loans never outnumber the copies, and `available == total - active loans` | `books_match_the_model` |
| A borrower never holds two copies of one title | `loans_match_the_model` (no duplicate active loan), `borrow` (a second borrow must give `409`) |
| A title can be borrowed again after it was returned | `borrow` expects `200` from the model whenever a copy is free and the borrower holds none |
| `GET /books/available` lists exactly the titles with a free copy | `available_list_matches_the_model` |
| A request that fails leaves the database unchanged | `check`: after every `4xx`, every row of every table equals the snapshot taken before the request |

Concurrent behaviour is not covered here (the state machine is sequential): see the concurrency tests.

---

## Contract Tests — Schemathesis

`tests/contract/test_openapi_contract.py`, run with `uv run pytest -m contract` (about 40 seconds;
the default `pytest` run skips it, and so does `mutmut`). [Schemathesis](https://schemathesis.readthedocs.io)
reads `/openapi.json` from the app (in-process, in-memory SQLite) and generates requests for every
operation: valid ones, and invalid ones (wrong types, missing fields, boundary values). Each response is checked against the
document: the status code is documented, the content type and body match the schema, there is no
`5xx`, valid input is accepted and invalid input is rejected. The run is deterministic
(`derandomize=True`, 50 examples per operation). Business rules stay in the hand-written suites.

Settings and exceptions, each with its reason:

| Setting | Reason |
|---|---|
| No extra query parameters are generated | FastAPI ignores unknown query parameters on purpose |
| `positive_data_acceptance` is off for an empty PATCH body from the "only required properties" scenario | Schemathesis builds `{}` there and ignores `minProperties: 1` |

**Stateful run.** `TestStatefulApi` chains calls (create, read, edit, borrow, return, delete) along the
OpenAPI `links` declared in `app/routers/links.py`: a created book or borrower feeds its `id` into the
next operation, and a borrow feeds its `book_id` and `borrower_id` into the return. Every scenario
starts on empty tables (`setup`), otherwise Hypothesis reports the replay as flaky. A second test,
`test_every_link_points_to_an_existing_operation`, fails when a link names an operation ID that is not
in the document, for example after a route rename.

What the first run found, and how it was fixed:

| Finding | Fix |
|---|---|
| `404` and `409` responses were not in the OpenAPI document | `responses=` on every route, with the problem schema |
| `400` (unparsable body) and `503` (readiness) were not documented | Documented as problem responses |
| An ID or `offset` above the INTEGER range gave `500` (`OverflowError`) | Path IDs `1` to `2**53 - 1`, same upper bound on `borrower_id` and `offset` |
| The PATCH schema allowed `null` and `{}`, and the server rejects both | `minProperties: 1` and no `null` in the schema |
| The ISBN had no `pattern`, so any string looked valid | A `pattern` that mirrors the validator |
| PATCH accepted unknown fields, so `{"": null}` looked valid but got `422` | PATCH bodies forbid unknown fields |

---

## End-to-End Tests — Real Server

`tests/e2e/`, run with `uv run pytest -m e2e`; the default `pytest` run skips them. Each test starts
`uvicorn asgi:app` as a subprocess on a free port, with `LIBRARY_DATABASE_URL` pointing to a
temporary file, and waits until `/health/ready` answers. The tests only use HTTP (no `import app`)
and the same clients and arrange fixtures as the other suites, over an `httpx2.Client` that does
not follow redirects. `tests/e2e/server.py` holds the `Server` helper (start, SIGTERM stop, restart,
the log file).

| Test | What it verifies |
|---|---|
| `test_liveness_answers_on_a_real_server` / `test_readiness_answers_on_a_real_server` | Both health endpoints answer `200` over a real socket |
| `test_server_starts_from_the_asgi_entry_point` | The real entry point starts, and the log shows the startup |
| `test_database_comes_from_the_environment` | Data written through the API lands in the file named by `LIBRARY_DATABASE_URL` |
| `test_collection_url_without_trailing_slash_redirects_with_307` | `GET /books` answers `307` to `/books/` and the client sees it |
| `test_create_book_returns_201_with_a_relative_location_header` | `Location` is `/books/{id}` |
| `test_unknown_route_is_a_problem_document` | `404`, type `about:blank`, `instance` is the path |
| `test_wrong_method_is_a_405_problem_document_with_an_allow_header` | `405` with an `Allow` header |
| `test_domain_error_travels_as_problem_json` | `404 book-not-found` with `application/problem+json` |
| `test_borrow_and_return_journey` | Borrow, list held books, return and history through the wire |
| `test_a_second_borrow_by_the_same_reader_is_refused` | `409` on a second copy for the same reader |
| `test_books_borrowers_and_loans_survive_a_restart` | After a restart the book, its copy count, the borrower and the open loan are all still there |
| `test_the_lending_rules_still_hold_after_a_restart` | A second borrow is still `409` and the return still works, so the unique index and counters survived |
| `test_a_restart_does_not_recreate_or_clear_existing_tables` | Two restarts in a row leave the data untouched (`create_all` does not wipe tables) |
| `test_sigterm_shuts_the_server_down_gracefully` | The log shows the application shutdown and the end of the process; the exit code is `-15` (uvicorn re-raises SIGTERM after a clean shutdown), not `-9` |
| `test_a_stopped_server_refuses_connections` | After the stop no request is answered |
| `test_a_borrow_span_is_flushed_on_shutdown` | A borrow made just before the stop shows up as a `book.borrow` span in the server output: the span buffer is flushed on shutdown |
| `test_the_borrow_metric_is_flushed_on_shutdown` | The same for the `books.borrowed_total` metric, which is otherwise exported only every 15 seconds |
| `test_two_servers_with_different_databases_do_not_share_data` | `LIBRARY_DATABASE_URL` decides which file a server uses |
| `test_an_unusable_database_url_stops_the_server_at_startup` | A database path that cannot be opened makes the server exit at startup (fail fast) |

## Static Security Analysis

**Tool**: [Bandit](https://bandit.readthedocs.io/)  
**Scope**: `app/` (all application code, excluding tests and `.venv`)  
**Runs**: automatically in CI on every push and PR (`lint.yml` → `bandit` job)

```bash
uv run bandit -r app/ -c pyproject.toml
```

Bandit checks for common Python security issues including hardcoded credentials,
insecure random number generators, SQL string concatenation, and unsafe
deserialization. Current baseline: **0 findings**.

---

## Coverage

Branch coverage is enabled and the build fails below **90%** (`[tool.coverage.report] fail_under`).

```bash
uv run pytest --cov=app --cov-report=term-missing
```

Business logic (services, routers, schemas, exceptions) is at 100%. The remaining gap is
`configure_otel()` in `app/telemetry.py`: tests deliberately run without telemetry, because the
console exporters start background threads that outlive the test session.
