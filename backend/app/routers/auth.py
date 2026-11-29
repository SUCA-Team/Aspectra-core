"""Bảng 5.56: /auth (UC07, UC08)."""

from fastapi import APIRouter, status

from app.core.db import DbSession
from app.core.deps import CurrentPrincipal
from app.core.errors import ErrorResponse
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    MeResponse,
    RegisterRequest,
    RegisterResponse,
)
from app.services.auth import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])
_401 = {401: {"model": ErrorResponse}}


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    responses={409: {"model": ErrorResponse}},
)
async def register(data: RegisterRequest, db: DbSession) -> RegisterResponse:
    user = await AuthService(db).register(data)
    return RegisterResponse(id=user.id, email=user.email, role=user.role)


@router.post("/login", responses=_401)
async def login(data: LoginRequest, db: DbSession) -> LoginResponse:
    return await AuthService(db).login(data.email, data.password)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, responses=_401)
async def logout(principal: CurrentPrincipal, db: DbSession) -> None:
    await AuthService(db).logout(principal.session.id)


@router.get("/me", responses=_401)
async def me(principal: CurrentPrincipal) -> MeResponse:
    u = principal.user
    return MeResponse(id=u.id, email=u.email, full_name=u.full_name, role=u.role)
