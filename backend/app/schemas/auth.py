from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints

from app.models.enums import UserRole

# Emails are stored lowercase (CHECK email = lower(email)).
Email = Annotated[EmailStr, AfterValidator(lambda v: v.lower())]
FullName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class RegisterRequest(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)
    full_name: FullName


class RegisterResponse(BaseModel):
    id: int
    email: str
    role: UserRole


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(max_length=128)


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int  # seconds
    role: UserRole


class MeResponse(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole
