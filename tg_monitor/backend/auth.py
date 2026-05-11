"""JWT auth + bcrypt-хеши + dependency для защиты роутов."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import AsyncSessionLocal, get_session
from models import User

pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def hash_password(p: str) -> str:
    return pwd.hash(p)


def verify_password(p: str, h: str) -> bool:
    try:
        return pwd.verify(p, h)
    except Exception:
        return False


def create_token(sub: str, ttl_hours: int | None = None) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=ttl_hours or settings.token_ttl_hours)
    return jwt.encode({"sub": sub, "exp": exp}, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> str | None:
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        return data.get("sub")
    except JWTError:
        return None


async def current_user(
    token: Annotated[str | None, Depends(oauth2)],
    s: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing token", headers={"WWW-Authenticate": "Bearer"})
    sub = decode_token(token)
    if not sub:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token", headers={"WWW-Authenticate": "Bearer"})
    user = (await s.execute(select(User).where(User.username == sub))).scalar_one_or_none()
    if not user or not user.enabled:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found or disabled")
    return user


async def require_admin(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin only")
    return user


async def seed_admin() -> None:
    """Создать админа из ENV, если нет ни одного юзера."""
    async with AsyncSessionLocal() as s:
        existing = (await s.execute(select(User).limit(1))).scalar_one_or_none()
        if existing:
            return
        u = User(
            username=settings.admin_user,
            password_hash=hash_password(settings.admin_pass),
            role="admin",
        )
        s.add(u)
        await s.commit()
