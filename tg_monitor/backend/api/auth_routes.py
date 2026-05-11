from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import create_token, current_user, hash_password, require_admin, verify_password
from database import get_session
from models import User

router = APIRouter(prefix="/auth", tags=["auth"])


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "user"


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


@router.post("/login", response_model=TokenOut)
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], s: Annotated[AsyncSession, Depends(get_session)]):
    u = (await s.execute(select(User).where(User.username == form.username))).scalar_one_or_none()
    if not u or not u.enabled or not verify_password(form.password, u.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials")
    u.last_login = datetime.utcnow()
    await s.commit()
    return TokenOut(
        access_token=create_token(u.username),
        user={"id": u.id, "username": u.username, "role": u.role},
    )


@router.get("/me")
async def me(user: Annotated[User, Depends(current_user)]):
    return {"id": user.id, "username": user.username, "role": user.role, "last_login": user.last_login.isoformat() if user.last_login else None}


@router.post("/change_password")
async def change_password(payload: PasswordChange, user: Annotated[User, Depends(current_user)], s: Annotated[AsyncSession, Depends(get_session)]):
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(400, "wrong old password")
    if len(payload.new_password) < 8:
        raise HTTPException(400, "min 8 chars")
    user.password_hash = hash_password(payload.new_password)
    await s.commit()
    return {"ok": True}


@router.get("/users")
async def list_users(_: Annotated[User, Depends(require_admin)], s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(User).order_by(User.id.asc()))).scalars().all()
    return [{"id": u.id, "username": u.username, "role": u.role, "enabled": u.enabled,
             "last_login": u.last_login.isoformat() if u.last_login else None,
             "created_at": u.created_at.isoformat() if u.created_at else None} for u in rows]


@router.post("/users")
async def create_user(payload: UserIn, _: Annotated[User, Depends(require_admin)], s: Annotated[AsyncSession, Depends(get_session)]):
    if len(payload.password) < 8:
        raise HTTPException(400, "min 8 chars")
    if (await s.execute(select(User).where(User.username == payload.username))).scalar_one_or_none():
        raise HTTPException(409, "username exists")
    u = User(username=payload.username, password_hash=hash_password(payload.password), role=payload.role)
    s.add(u)
    await s.commit()
    return {"id": u.id}


@router.delete("/users/{uid}")
async def delete_user(uid: int, admin: Annotated[User, Depends(require_admin)], s: Annotated[AsyncSession, Depends(get_session)]):
    if uid == admin.id:
        raise HTTPException(400, "cannot delete yourself")
    u = await s.get(User, uid)
    if not u:
        raise HTTPException(404, "not found")
    await s.delete(u)
    await s.commit()
    return {"ok": True}
