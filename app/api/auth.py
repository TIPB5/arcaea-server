"""Auth / account routes (protocol §1.1, §9).

POST auth/login            — Basic base64(name:password) + form grant_type
POST auth/login/oauth/     — OAuth stub (error 151)
POST account/oauth | user  — register (login-on-register)
POST account/me/request_delete — account deletion request
GET  user/me/migration_code    — 7.x migration-code stub (error 151)
"""
from __future__ import annotations

import base64
import binascii
from typing import Any

from fastapi import Depends, Form, Header, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import create_token, hash_password
from ..db import get_db
from ..models import User
from . import ApiError, make_router, ok, routed

router = make_router()

_USER_ID_BASE = 2_000_001


def _parse_basic(authorization: str | None) -> tuple[str, str]:
    if not authorization or not authorization.lower().startswith("basic "):
        raise ApiError(104, "missing basic authorization")
    raw = authorization.split(" ", 1)[1].strip()
    try:
        decoded = base64.b64decode(raw).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        raise ApiError(104, "malformed basic authorization")
    if ":" not in decoded:
        raise ApiError(104, "malformed basic authorization")
    name, password = decoded.split(":", 1)
    return name, password


def _next_user_id(db: Session) -> int:
    top = db.query(func.max(User.id)).scalar() or 0
    return max(_USER_ID_BASE, int(top) + 1)


@routed(router, "POST", "/auth/login")
async def login(
    request: Request,
    grant_type: str = Form(default=""),
    username: str = Form(default=""),
    password: str = Form(default=""),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Login — flat response, no ``value`` wrapper (protocol §0.3).

    Accepts credentials from Basic auth (official client), or form/JSON body
    (compat fallback). Identifier may be username, email, display name or
    usercode — mirroring the official "Email, ID or Username" field.
    """
    name = pw = ""
    if authorization and authorization.lower().startswith("basic "):
        name, pw = _parse_basic(authorization)
    else:
        ct = (request.headers.get("content-type") or "").lower()
        try:
            if "json" in ct:
                body = await request.json()
                name = str(body.get("username") or body.get("name") or "")
                pw = str(body.get("password") or "")
            else:
                form = await request.form()
                name = str(form.get("username") or form.get("name") or "")
                pw = str(form.get("password") or "")
        except Exception:
            pass
    if not name and not pw:
        raise ApiError(104, "missing credentials")
    from sqlalchemy import or_
    user = db.query(User).filter(or_(User.username == name,
                                    User.email == name,
                                    User.name == name,
                                    User.usercode == name)).first()
    from ..auth import verify_password
    if user is None or not verify_password(pw, user.password_hash):
        raise ApiError(104, "wrong username or password")
    token = create_token(db, user, request.headers.get("deviceid"))
    return {
        "success": True,
        "token_type": "Bearer",
        "user_id": user.id,
        "access_token": token,
    }


@routed(router, "POST", "/auth/login/oauth/")
def login_oauth() -> dict[str, Any]:
    """Official OAuth login is not replicated — error 151 (feature unavailable)."""
    raise ApiError(151, "oauth login is not supported")


@routed(router, "POST", "/account/oauth")
@routed(router, "POST", "/user")
def register(
    request: Request,
    name: str = Form(...),
    password: str = Form(...),
    email: str = Form(...),
    device_id: str = Form(default="low_version"),
    is_allow_marketing_email: str = Form(default="false"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register (account/oauth == user); registers *and* logs in."""
    name = name.strip()
    email = email.strip()
    if not (3 <= len(name) <= 16):
        raise ApiError(101, "username must be 3..16 characters")
    if not (8 <= len(password) <= 32):
        raise ApiError(104, "password must be 8..32 characters")
    if not (4 <= len(email) <= 64) or "@" not in email or "." not in email:
        raise ApiError(115, "invalid email")
    if db.query(User).filter(User.username == name).first():
        raise ApiError(101, "username taken")
    if db.query(User).filter(User.email == email).first():
        raise ApiError(102, "email already registered")

    user = User(
        id=_next_user_id(db),
        username=name,
        password_hash=hash_password(password),
        email=email,
        name=name,
        usercode="",
        is_allow_marketing_email=is_allow_marketing_email.lower() == "true",
    )
    from ..auth import make_usercode
    user.usercode = make_usercode(db)
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_token(db, user, device_id)
    return ok({"user_id": user.id, "access_token": token})


@routed(router, "POST", "/account/me/request_delete")
@routed(router, "POST", "/user/me/request_delete")
def request_delete(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Deletion request — acknowledged but not executed on the private server."""
    from . import require_user
    user = require_user(db, authorization)
    return ok({"user_id": user.id})


@routed(router, "GET", "/user/me/migration_code")
def migration_code(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """7.x account-migration code — stub, error 151 (structure unverified)."""
    from . import require_user
    require_user(db, authorization)
    raise ApiError(151, "migration code is not supported")
