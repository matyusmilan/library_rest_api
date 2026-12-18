# Test Strategy

This page explains **why** the project is tested the way it is: what we are afraid of, which test
levels answer which fear, and which decisions we made on the way. [TESTING.md](TESTING.md) lists
every test case and how to run it. [ROADMAP.md](ROADMAP.md) lists what is not done yet.

## 1. Scope and quality goals

The system is a small REST API (books, borrowers, loans) on FastAPI and SQLAlchemy. It is small,
but the one part that can go wrong in an expensive way is **lending under concurrency**: two
people must never get the last copy of a title, and the numbers must always add up.

| Quality goal | What it means here | Main evidence |
|---|---|---|
| **Correct lending** | `available_copies == total_copies - active loans`, never negative, never above the total. A borrower holds at most one copy of a title. | Property, concurrency, integration tests, database constraints |
| **Honest error contract** | Every error is an RFC 9457 `application/problem+json` document with a stable `type`. No internals leak. | Error-format tests, contract tests, security tests |
| **Safe on bad input** | Invalid, hostile or malformed input is refused at the edge and never reaches the database. | Security tests, Schemathesis |
| **Same behaviour on two databases** | The rules hold on SQLite (default) and on PostgreSQL. | The `postgres` suite |
| **Tests that can be trusted** | A test fails when the code is wrong, and not otherwise. | Mutation testing, parallel and random-order runs |

Out of scope today: authentication, performance and fault injection. They are on the roadmap
(items 4, 5 and 6), not forgotten.

## 2. Risks and where each one is tested

The levels below were chosen from this list, not the other way round.

| Risk | Likelihood and impact | Answered by |
|---|---|---|
| Two requests take the last copy | Real (check-then-write is the classic mistake). High impact | Conditional `UPDATE`, concurrency tests with real threads, the property state machine, a database `CHECK` |
| A borrow races a delete | Real. It happened on a real server. Medium impact | `test_concurrency.py`, a unit test of the fix, the PostgreSQL suite |
| SQLite hides a bug that PostgreSQL shows | Real. Different locking and isolation. High impact | The `database_engine` fixture runs the same test on both |
| A new error breaks the error contract | Likely over time. Medium impact | One test per domain error, an `assert_problem` helper, Schemathesis |
| Weak tests that pass whatever the code does | Hidden, so it is the most dangerous. | Mutation testing (578 of 578 mutants killed) |
| Injection or malformed input | Standard web risk | Security suite, Bandit, Schemathesis |
| The documentation drifts from the API | Likely | OpenAPI tests pin the endpoint list, title and version |

## 3. Test levels and what each one proves

```
            e2e (20)            a real server in a subprocess
          contract (3)          the API against its own OpenAPI document
         property (1)           generated sequences against a model
      concurrency (5) + postgres (71 runs of the same scenarios)
     security (64)              black-box input and HTTP robustness
    integration (197)           the whole HTTP stack, in-memory SQLite
   unit (149)                   the service layer, database mocked
```

The default run is the lower five levels (415 tests, about 17 s serial). The upper levels and the
PostgreSQL run are **opt-in** through markers, because they are slower or need more setup.

| Level | Marker | Tests | What it proves | What it cannot prove |
|---|---|---|---|---|
| Unit | `unit` | 149 | Business rules and the exact domain exception, in milliseconds, with the `Session` mocked | That the SQL is right. It checks the order of calls |
| Integration | `integration` | 197 | The real HTTP stack, validation, status codes, the error format, the database constraints | Real concurrency (one connection) and PostgreSQL behaviour |
| Security | `security` | 64 | Boundaries, ISBN format, SQL injection, JSON and header robustness | Authentication (there is none yet) |
| Concurrency | `concurrency` | 5 | No double lending, no lost update, delete and resize races, with real threads on a file database | Timing in every possible interleaving. It samples |
| PostgreSQL | `postgres` | 71 | The same scenarios hold on PostgreSQL, and what the isolation level would break | Other databases |
| Property | `property` | 1 state machine | The lending invariants over sequences nobody wrote by hand, against a small model | Concurrency (the sequences are sequential) |
| Contract | `contract` | 3 | The responses match the OpenAPI document, including a stateful run along its links | Business meaning, only shape |
| End-to-end | `e2e` | 20 | The whole system as deployed: real uvicorn, real HTTP, OTel and the lifespan | Fine detail. It is slow, so it stays small |

**Where does a new test go?** Start at the lowest level that can fail for the right reason.
- A rule in the service, with no SQL involved: **unit**.
- Anything a client sees (status, body, header): **integration**.
- A race or a transaction: **concurrency**, and the PostgreSQL run if the databases may differ.
- A rule that must hold for all inputs or all sequences: extend the **property** model, not
  another example.
- Behaviour that needs a real process (startup, shutdown, telemetry): **e2e**.

## 4. Decisions and why

| # | Question | Options | Chosen | Why, and what it costs |
|---|---|---|---|---|
| 1 | How to make the lending rule safe | Read, check, write in Python; a lock; one conditional SQL statement | **Conditional `UPDATE ... WHERE available_copies > 0`**, with a `CHECK` and a partial unique index | The check-then-write version has a race condition. The database is the only place that sees all writers. Cost: the SQL is part of the contract and must not be "tidied" into a repository. The tests guard it |
| 2 | Mock the database in the service tests? | Always mock; never mock; mock only in unit tests | **Mock in the unit tests, real database in all others** | Unit tests are fast and pin the exception type. The weakness is known: they check call order and break on refactoring (see the roadmap). The integration and concurrency tests carry the real guarantees |
| 3 | Which database for tests | Only SQLite; only PostgreSQL; both | **SQLite in memory by default, PostgreSQL opt-in, one fixture for both** | SQLite is fast and needs nothing. PostgreSQL has different locking, so it is run too, with the same test code and no copies. Cost: the PostgreSQL run needs Docker or a server |
| 4 | How integration tests call the API | `client.post("/books/", ...)` everywhere; a support layer | **A support layer** (`tests/support/`): clients, builders, `assert_problem` | One place for URLs and payloads, so a test reads as behaviour. It does not import from `app`, so it can later drive a real server, and a test never validates the API with the server's own models |
| 5 | Who asserts the setup | The client; the test; nobody | **Arrange fixtures assert only that setup worked. The test asserts the behaviour.** | A broken setup fails loudly and a client never hides the response a test needs |
| 6 | Test data | Fixed ISBNs and e-mails; random; counters | **Unique values from a counter** | Deterministic and collision-free, also with parallel workers and a shared database |
| 7 | Races | Mock a race; real threads | **Real threads on a file-based database** | A mock cannot show a lock or an isolation level. The in-memory single-connection setup cannot show a race at all. Cost: the tests are timing-sensitive, so they run apart and serially |
| 8 | Beyond hand-written examples | More examples; a model-based test | **A Hypothesis state machine with a model** | Examples only test what we thought of. A new rule changes the model, not a list of cases. Cost: about 40 s, so it is opt-in with its own CI job |
| 9 | Is coverage enough? | A high coverage number; mutation testing | **Both: coverage is a gate, mutation testing is the proof** | Coverage shows what ran, not what would be noticed. The first mutation run found 82 surviving mutants (a delete without its `WHERE`, unpinned error details). Each was fixed with a test or marked as an equivalent mutant with the reason. Score: 496 of 496 |
| 10 | Coverage threshold | 100%; none; 90% | **90% with branch coverage, currently 98.3%, never lowered** | The gap is deliberate: `configure_otel()` starts background threads that break the test run, so it is not forced with mocking |
| 11 | The API contract | Hand-written schema checks; generated checks | **Schemathesis, plus tests that pin the OpenAPI document** | It finds inputs a person would not write. Cost: another dependency, opt-in |
| 12 | Security | Bandit only; black-box tests only | **Both** | Bandit reads the code and cannot see behaviour. The black-box suite sends hostile input and checks the response. Neither replaces the other |
| 13 | Error format | Ad hoc JSON; one standard | **RFC 9457 for every error, the `type` derived from the exception class name** | Clients get one shape. A new business error is a new class and the handler does not change. Cost: renaming an exception is a breaking change |
| 14 | Faster runs | Run everything serial; parallel with `pytest-xdist` | **`-n auto` in CI for the unit, integration and security tests and the coverage run. Local runs and the concurrency suite stay serial** | Measured: 12.1 s serial, 7.5 s with 4 workers, 357 tests, 10 repeated runs and 5 random orders all passed. The concurrency tests use threads and are sensitive to CPU load. Do not combine `-n` with `mutmut` |
| 15 | Telemetry in tests | Real exporter; off | **Off** (`create_app(configure_telemetry=False)`), but spans and metrics are read back from in-memory recorders | The console exporter's threads cause `ValueError: I/O operation on closed file`. The behaviour is still pinned |
| 16 | A module-level `app` | Yes; a factory | **`create_app()` factory, engine injected** | Tests pass an in-memory engine, so nothing writes `library.db`, and nothing starts at import |
| 17 | How results are reported | Console output only; JUnit XML; Allure | **Allure, one merged report from all jobs, published to GitHub Pages with history** | A reader outside the team sees the test levels, the trend and the failure categories without opening a log. The cost: a Java-based CLI in CI (version pinned, checksum verified), and a `gh-pages` branch. The coverage run is left out, so no test is counted twice |
| 18 | Performance and fault injection | Now; later | **Later, written down in the roadmap with the open questions** | They need decisions about the API first (for example a `503`), and a load test says little on a shared CI runner |
| 19 | A contract tool says the API is stricter than its document | Ignore the check; relax the API; make the document say what the API does | **One e-mail pattern, enforced and documented**, and `EmailStr` removed | Schemathesis 4.36 (Dependabot PR) found that `0@0.test` is valid by the OpenAPI `format: email` but refused by `email-validator`. Ignoring the check hides the gap, and accepting reserved domains is not what we want. The pattern is the single source for both, and a Hypothesis test generates addresses from it. Cost: a narrower, ASCII-only address form and no deliverability or reserved-domain check |

## 5. How the suites run

| Where | What | When |
|---|---|---|
| Local, default | `uv run pytest`: unit, integration, security, concurrency | Every change |
| Local, opt-in | `-m property`, `-m postgres`, `-m contract`, `-m e2e` | When the related area changes |
| Local, slow | `uv run mutmut run` (2 to 3 minutes) | After a change in `app/` or its tests, and before and after a test refactoring |
| CI `test` | Unit, integration and security in parallel, concurrency serial, then a coverage run in parallel | Every push and pull request |
| CI `postgres`, and `suites` (a matrix of `e2e`, `contract`, `property`) | One job per opt-in suite | Every push and pull request |
| CI lint | Ruff (lint and format), Bandit and the pre-commit hooks (English-only text, `uv.lock` check, YAML and TOML) | Every push and pull request |
| CI audit | `uv audit`: known vulnerabilities in `uv.lock`. Dependabot proposes the fix as a pull request | Every push and pull request, and weekly |
| CI `report` | Merges the results of all jobs into one Allure report: artifact and run summary every time, GitHub Pages with history on `main` | After the other jobs, also when one of them failed |

Mutation testing is not in CI yet. It is a local gate by agreement (see
[Mutation testing](TESTING.md#mutation-testing)). That is a weakness, and it showed: when the score
was measured again after the project had grown, the documented 496 of 496 had become 9 survivors
and 44 mutants without a test, and no check had noticed. Running it on a schedule is the next
step.

### What triggers what

Three workflows start at the same time and do not wait for each other. A pull request can be
merged when all of them are green.

```mermaid
flowchart TD
  subgraph LOCAL["Your machine"]
    direction TB
    COMMIT["git commit"] --> HOOKS["pre-commit hooks<br/>ruff lint + format, uv.lock check,<br/>English-only text, YAML/TOML,<br/>commit message format"]
    MUT["uv run mutmut run<br/>(by hand, 2-3 min, not in CI)"]
  end

  HOOKS -->|git push| PUSH(["push to main"])
  PR(["pull request to main<br/>(you or Dependabot)"])
  CRON(["every Monday 06:00"])
  DEP(["Dependabot, weekly<br/>opens update PRs"]) --> PR

  PUSH --> CI
  PR --> CI
  PUSH --> LINT
  PR --> LINT
  PUSH --> AUDIT
  PR --> AUDIT
  CRON --> AUDIT

  subgraph CI["CI (ci.yml): all jobs start at once"]
    direction TB
    TEST["test<br/>unit, integration, security (-n auto)<br/>concurrency (serial)<br/>coverage run, fails below 90%"]
    PG["postgres<br/>71 tests on PostgreSQL 17"]
    SUITES["suites (matrix)<br/>e2e | contract | property"]
    REPORT["report (report.yml)<br/>runs after all three,<br/>also if one of them failed"]
    TEST --> REPORT
    PG --> REPORT
    SUITES --> REPORT
  end

  subgraph LINT["Lint (lint.yml): 3 jobs in parallel"]
    direction TB
    RUFF["ruff<br/>lint + format check"]
    BANDIT["bandit<br/>security scan of app/"]
    PCJOB["pre-commit<br/>all hooks on all files<br/>(ruff hooks skipped)"]
  end

  subgraph AUDITG["Dependency audit (audit.yml)"]
    AUDIT["uv audit<br/>known vulnerabilities in uv.lock"]
  end

  REPORT --> ART["Allure report as artifact<br/>+ summary table<br/>(every run)"]
  REPORT -->|only push to main| PAGES["GitHub Pages<br/>report with history"]

  CI --> GATE{"All green?"}
  LINT --> GATE
  AUDIT --> GATE
  GATE -->|yes| MERGE["PR can be merged"]
  GATE -->|no| FIX["fix, or the Dependabot PR waits"]

  classDef trigger fill:#e8f0fe,stroke:#4a6fa5;
  classDef gate fill:#fff4d6,stroke:#b8860b;
  class PUSH,PR,CRON,DEP trigger;
  class GATE gate;
```

| Event | CI | Lint | Dependency audit |
|---|---|---|---|
| `git commit` (local) | | the pre-commit hooks | |
| Push to `main` | runs | runs | runs |
| Pull request to `main` | runs | runs | runs |
| Every Monday 06:00 | | | runs |
| Dependabot, weekly | | | opens update PRs, which start the rows above |
| By hand | | | `mutmut run` (local only) |

## 6. Quality gates and exit criteria

A change is done when all of this holds:
1. The default run is green, and so is every opt-in suite the change touches.
2. Coverage stays at or above 90%. Services, routers, schemas and exceptions stay at 100%.
3. Ruff, the format check, Bandit and the pre-commit hooks are clean. The hooks run on every
   commit and again in CI, because `--no-verify` can skip them locally.
4. The number of surviving mutants did not grow. A survivor is fixed with a test or marked as an
   equivalent mutant, with the reason.
5. Test names are kept when a test is refactored (compare `pytest --collect-only -q`).
6. A new rule or error is in the README and in `TESTING.md`. Everything in the repository is in
   English.

## 7. Known limits

These come from decisions above. The roadmap holds the full list.
- The service unit tests are tied to the call order (decision 2).
- The property suite is sequential. Concurrency is covered by its own suite, which samples
  interleavings.
- Under `REPEATABLE READ` on PostgreSQL a second writer would fail with a serialization error.
  The application relies on `READ COMMITTED` and has no retry. This is proven by a test and
  documented, not hidden.
- No authentication, load or fault tests yet.
- Timing-based tests can only lower the chance of a missed race, not remove it.

## 8. Suggested reading order

[README.md](README.md) for what the API does, then this page for why it is tested this way,
[TESTING.md](TESTING.md) for each test case, and [ROADMAP.md](ROADMAP.md) for what comes next.
