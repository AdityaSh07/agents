from collections.abc import Callable
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth.security import COOKIE_NAME, read_token
from app.db.models import Employee, Role
from app.db.session import get_db

DbSession = Annotated[Session, Depends(get_db)]


def current_user(
    db: DbSession, token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None
) -> Employee:
    employee_id = read_token(token) if token else None
    employee = db.get(Employee, employee_id) if employee_id is not None else None
    # Gives the connection back. A streamed reply lasts long and needs others, so holding this
    # one would leave everybody waiting once enough people are chatting.
    db.commit()
    if employee is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not logged in")
    return employee


CurrentUser = Annotated[Employee, Depends(current_user)]


def require_role(*roles: Role | str) -> Callable[[Employee], Employee]:
    """The role is read from the database, so a role change applies immediately."""
    allowed = {Role(r) for r in roles}

    def check(user: CurrentUser) -> Employee:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this")
        return user

    return check
