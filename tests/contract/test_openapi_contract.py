"""
Contract tests: Schemathesis generates requests from the app's own OpenAPI document and
checks every response against it (documented status code, content type, body schema, no 5xx).
Business rules stay in the hand-written suites; this suite only checks the API contract.
"""

import pytest
import schemathesis
from fastapi import FastAPI
from hypothesis import HealthCheck, settings
from schemathesis.generation.meta import CoverageScenario
from schemathesis.specs.openapi.checks import positive_data_acceptance, unsupported_method
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app

schema = schemathesis.pytest.from_fixture("api_schema")


def _build_app() -> FastAPI:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def get_test_db():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app = create_app(configure_telemetry=False, db_engine=engine)
    app.dependency_overrides[get_db] = get_test_db
    return app


@pytest.fixture(scope="module")
def api_schema():
    api_schema = schemathesis.openapi.from_asgi("/openapi.json", _build_app())
    # FastAPI ignores unknown query parameters on purpose, so they are not negative data.
    api_schema.config.generation.allow_extra_parameters = False
    return api_schema


def _is_empty_patch_body_from_required_only_scenario(case) -> bool:
    """Schemathesis builds `{}` for "only required properties" and ignores `minProperties`."""
    phase_data = case.meta.phase.data
    return (
        case.method == "PATCH"
        and case.body == {}
        and getattr(phase_data, "scenario", None) == CoverageScenario.OBJECT_ONLY_REQUIRED
    )


@schema.parametrize()
@settings(
    max_examples=50,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
def test_api_follows_its_openapi_contract(case):
    # `PATCH /books/available` reaches the `/{book_id}` route and gets 422 instead of 405.
    excluded_checks = [unsupported_method]
    if _is_empty_patch_body_from_required_only_scenario(case):
        excluded_checks.append(positive_data_acceptance)
    case.call_and_validate(excluded_checks=excluded_checks)


def test_every_link_points_to_an_existing_operation(api_schema):
    document = api_schema.raw_schema
    operation_ids = {
        operation["operationId"]
        for path_item in document["paths"].values()
        for operation in path_item.values()
    }
    linked_ids = {
        link["operationId"]
        for path_item in document["paths"].values()
        for operation in path_item.values()
        for response in operation["responses"].values()
        for link in response.get("links", {}).values()
    }
    assert linked_ids
    assert linked_ids <= operation_ids


def _build_state_machine():
    app = _build_app()
    state_schema = schemathesis.openapi.from_asgi("/openapi.json", app)
    state_schema.config.generation.allow_extra_parameters = False

    class StatefulApi(state_schema.as_state_machine()):
        def setup(self):
            # Every scenario starts on empty tables, otherwise a replay sees earlier data
            # and Hypothesis reports the run as flaky.
            with app.state.engine.begin() as connection:
                for table in reversed(Base.metadata.sorted_tables):
                    connection.execute(table.delete())

    return StatefulApi


TestStatefulApi = _build_state_machine().TestCase
TestStatefulApi.settings = settings(
    max_examples=25,
    stateful_step_count=6,
    derandomize=True,
    deadline=None,
    suppress_health_check=list(HealthCheck),
)
