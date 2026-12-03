"""Auth: username+password login, bearer tokens."""
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Header
from passlib.hash import bcrypt
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User, Token


def hash_password(pw: str) -> str:
    return bcrypt.hash(pw)


def verify_password(pw: str, pw_hash: str) -> bool:
    try:
        return bcrypt.verify(pw, pw_hash)
    except Exception:
        return False


def make_usercode(db: Session) -> str:
    while True:
        code = f"{secrets.randbelow(10**9):09d}"
        if not db.query(User).filter(User.usercode == code).first():
            return code


def create_token(db: Session, user: User, device_id: str | None = None) -> str:
    tok = secrets.token_urlsafe(32)
    db.add(Token(
        user_id=user.id,
        token=tok,
        device_id=device_id,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=settings.token_ttl_seconds),
    ))
    db.commit()
    return tok


def authenticate(db: Session, username: str, password: str) -> User | None:
    user = db.query(User).filter(User.username == username).first()
    if user and verify_password(password, user.password_hash):
        return user
    return None


def current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    tok = authorization.split(" ", 1)[1].strip()
    row = db.query(Token).filter(Token.token == tok).first()
    if not row or row.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="invalid token")
    return row.user
