from fastapi import APIRouter

from app.api.dependencies import Database
from app.database.queries import fetch_one

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
def ready(connection: Database) -> dict[str, str]:
    fetch_one(connection, "SELECT 1 AS ok FROM revoked_tokens LIMIT 1")  # needs migrations
    return {"status": "ready"}
