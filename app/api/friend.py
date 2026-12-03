"""Friend routes (protocol §1.6, §8.1).

GET  friend/me        — friend list with ranking data
POST friend/me/add    — form friend_code (9-digit user code)
POST friend/me/delete — form friend_id
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Form, Header
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Friendship, User
from . import (ApiError, friend_dict, make_router, now_ms, ok, require_user,
               routed, user_dep)

router = make_router()


def _friends(db: Session, user: User) -> list[dict]:
    ids = [r.friend_id for r in db.query(Friendship)
           .filter(Friendship.user_id == user.id).all()]
    if not ids:
        return []
    users = db.query(User).filter(User.id.in_(ids)).all()
    entries = [friend_dict(db, user, f) for f in users]
    entries.sort(key=lambda e: (e.get("recent_score") or [{}])[0].get("time_played", 0),
                 reverse=True)
    return entries


@routed(router, "GET", "/friend/me")
def friend_me(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok({"friends": _friends(db, user)})


@routed(router, "POST", "/friend/me/add")
def friend_add(
    friend_code: str = Form(...),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    other = db.query(User).filter(User.usercode == friend_code.strip()).first()
    if other is None:
        raise ApiError(401, "user not found")
    if other.id == u.id:
        raise ApiError(604, "cannot add yourself")
    exists = (db.query(Friendship)
              .filter(Friendship.user_id == u.id, Friendship.friend_id == other.id)
              .first())
    if exists is not None:
        raise ApiError(602, "already friends")
    count = db.query(Friendship).filter(Friendship.user_id == u.id).count()
    if count >= int(u.max_friend or 50):
        raise ApiError(601, "friend list full")
    db.add(Friendship(user_id=u.id, friend_id=other.id))
    db.commit()
    ts = now_ms()
    return ok({"user_id": u.id, "updatedAt": ts, "createdAt": ts,
               "friends": _friends(db, u)})


@routed(router, "POST", "/friend/me/delete")
def friend_delete(
    friend_id: int = Form(...),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = (db.query(Friendship)
            .filter(Friendship.user_id == u.id, Friendship.friend_id == friend_id)
            .all())
    for row in rows:
        db.delete(row)
    db.commit()
    ts = now_ms()
    return ok({"user_id": u.id, "updatedAt": ts, "createdAt": ts,
               "friends": _friends(db, u)})
