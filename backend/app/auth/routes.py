from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.auth.deps import CurrentUser, DbSession
from app.auth.security import COOKIE_NAME, create_token, hash_password, verify_password
from app.config import get_settings
from app.db.models import Employee, Role
from app.db.seed import credit_quotas
from app.limits import LOGIN, SIGN_UP, limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=128)  # bounds the Argon2 work per request


class RegisterRequest(BaseModel):
    name: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]*$"
    )]
    email: Annotated[str, StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=255, pattern=r"^[^@\s\x00]+@[^@\s\x00]+$"
    )]
    password: str = Field(min_length=8, max_length=128)
    role: Role = Role.EMPLOYEE  # only a demo lets people choose another one


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    email: str
    role: Role


def _log_in(response: Response, employee: Employee) -> Employee:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        create_token(employee.id),
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return employee


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(SIGN_UP)
def register(
    request: Request, body: RegisterRequest, response: Response, db: DbSession
) -> Employee:
    """Create an account that reports to the first manager, with this year's leave."""
    if body.role != Role.EMPLOYEE and not get_settings().demo_mode:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "New accounts can only be employees.")
    manager = db.scalar(
        select(Employee).where(Employee.role == Role.MANAGER).order_by(Employee.id).limit(1)
    )
    if manager is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "There is no manager yet, so nobody could approve requests."
        )
    employee = Employee(
        name=body.name, email=body.email, password_hash=hash_password(body.password),
        role=body.role, manager_id=manager.id, team_id=manager.team_id,
    )
    db.add(employee)
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    credit_quotas(db)
    db.commit()
    return _log_in(response, employee)


@router.post("/login", response_model=UserOut)
@limiter.limit(LOGIN)
def login(request: Request, body: LoginRequest, response: Response, db: DbSession) -> Employee:
    email = body.email.strip().lower()
    employee = db.scalar(select(Employee).where(Employee.email == email))
    if not verify_password(body.password, employee.password_hash if employee else None):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    return _log_in(response, employee)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME, httponly=True, secure=get_settings().cookie_secure, samesite="lax"
    )


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> Employee:
    return user
