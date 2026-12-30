from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.database import DbConnection
from app.core.security import CurrentUser, create_access_token
from app.repositories import users
from app.schemas import LoginRequest, LoginResponse, User

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=LoginResponse)
def login(
    body: LoginRequest,
    conn: DbConnection,
    settings: Annotated[Settings, Depends(get_settings)],
):
    user = users.find_by_email(conn, body.email)
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "No account was found for this email."
        )
    return {
        "access_token": create_access_token(user["user_id"], settings),
        "user": user,
    }


@router.get("/me", response_model=User)
def me(user: CurrentUser):
    return user
