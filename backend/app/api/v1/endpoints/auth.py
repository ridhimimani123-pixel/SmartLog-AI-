from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_current_user, get_db, get_settings, require_role
from app.core.config import Settings
from app.core.security import (
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.avatar import avatar_color
from app.db.models import User, utcnow
from app.schemas import LoginIn, RefreshIn, RegisterIn, TokenOut, UserOut, UserPatch
from app.services.audit import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])
users_router = APIRouter(prefix="/users", tags=["users"])


def _token_response(user: User, settings: Settings) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(str(user.id), user.role, settings),
        refresh_token=create_refresh_token(str(user.id), user.role, settings),
        expires_in=settings.access_token_minutes * 60,
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    email = payload.email.lower()
    if db.execute(select(User.id).where(User.email == email)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="email is already registered")
    user = User(
        email=email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role="viewer",
        avatar_color=avatar_color(email),
    )
    db.add(user)
    db.flush()
    record_audit(
        db,
        user_id=user.id,
        action="auth.register",
        entity_type="user",
        entity_id=user.id,
        meta={"email": email},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(user)
    return _token_response(user, settings)


@router.post("/login", response_model=TokenOut)
def login(
    payload: LoginIn,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    user = db.execute(select(User).where(User.email == payload.email.lower())).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="account is disabled")
    user.last_login_at = utcnow()
    db.commit()
    db.refresh(user)
    return _token_response(user, settings)


@router.post("/refresh", response_model=TokenOut)
def refresh(
    payload: RefreshIn,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenOut:
    try:
        claims = decode_token(payload.refresh_token, settings, expected_type="refresh")
    except TokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="user is inactive")
    return _token_response(user, settings)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@users_router.get("", response_model=list[UserOut])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_role("admin")),
) -> list[User]:
    return list(db.execute(select(User).order_by(User.id)).scalars())


@users_router.patch("/{user_id}", response_model=UserOut)
def patch_user(
    user_id: int,
    payload: UserPatch,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_role("admin")),
) -> User:
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="user not found")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(target, key, value)
    record_audit(
        db,
        user_id=admin.id,
        action="user.update",
        entity_type="user",
        entity_id=target.id,
        meta=changes,
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(target)
    return target
