from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.health import HealthResponse
from app.schemas.problem import UNAVAILABLE_PROBLEM_RESPONSE
from app.services import health_service

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def get_liveness() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get(
    "/ready",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: UNAVAILABLE_PROBLEM_RESPONSE},
)
def get_readiness(db: Session = Depends(get_db)) -> HealthResponse:
    try:
        health_service.check_database(db)
    except SQLAlchemyError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="The database is not reachable."
        ) from None
    return HealthResponse(status="ok")
