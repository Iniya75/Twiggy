from fastapi import APIRouter, HTTPException

from app.api.dependencies import CurrentUser, Database
from app.schemas.profile import Profile, ProfileUpdate
from app.services import accounts

router = APIRouter(prefix="/api/profile", tags=["profile"])


@router.get("", response_model=Profile)
def read_profile(user: CurrentUser, connection: Database) -> Profile:
    try:
        return accounts.get_profile(connection, user.user_id)
    except accounts.ProfileMissing:
        raise HTTPException(404, "Profile not found") from None


@router.patch("", response_model=Profile)
def change_profile(body: ProfileUpdate, user: CurrentUser, connection: Database) -> Profile:
    try:
        return accounts.update_profile(connection, user.user_id, body)
    except accounts.ProfileMissing:
        raise HTTPException(404, "Profile not found") from None
