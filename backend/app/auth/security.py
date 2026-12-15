from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from jose import JWTError, jwt

from app.clock import utcnow
from app.config import get_settings

ALGORITHM = "HS256"
COOKIE_NAME = "access_token"

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
# Checked when the email is unknown, so response time does not reveal which emails exist
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def create_token(employee_id: int) -> str:
    settings = get_settings()
    now = utcnow()
    claims = {
        "sub": str(employee_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(claims, settings.jwt_secret, algorithm=ALGORITHM)


def read_token(token: str) -> int | None:
    """Employee id from a valid token, otherwise None."""
    try:
        claims = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
        return int(claims["sub"])
    except (JWTError, KeyError, ValueError):
        return None
