"""Purchase / payment routes (protocol §1.8).

Private-server policy: every purchase succeeds (曲包全解锁).  The purchase is
recorded in the ``purchases`` table so ``user/me`` reports it, but no currency
is actually charged.

GET  purchase/bundle/pack | single | bundle — store listings
POST purchase/me/pack | item | ticket | ticket/restore | redeem
POST purchase/me/stamina/fragment | friend/fragment
POST purchase/paymentlink
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import Depends, Form, Header
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Purchase, User
from . import (ApiError, make_router, now_ms, ok, pack_catalog, require_user,
               routed, song_catalog, user_dep)

router = make_router()

_FRAG_CODE = re.compile(r"^fragment(\d+)$")
_USED_CODES: set[str] = set()

STAMINA_MAX = 12
FRAG_STAMINA_COOLDOWN_MS = 24 * 60 * 60 * 1000   # error 905 window


def _record(db: Session, user: User, sku: str, kind: str) -> None:
    row = (db.query(Purchase)
           .filter(Purchase.user_id == user.id, Purchase.sku == sku).first())
    if row is None:
        db.add(Purchase(user_id=user.id, sku=sku, kind=kind))
    else:
        row.kind = kind
        db.add(row)
    db.commit()


# ---------------------------------------------------------------- listings

@routed(router, "GET", "/purchase/bundle/pack")
def bundle_pack(db: Session = Depends(get_db)) -> dict[str, Any]:
    out = []
    for pack in pack_catalog(db):
        pid = str(pack.get("id") or pack.get("name") or "")
        if not pid:
            continue
        out.append({
            "name": pid,
            "price": int(pack.get("price", 500)),
            "orig_price": int(pack.get("orig_price", pack.get("price", 500))),
            "items": [{"type": "pack", "id": pid, "is_available": True}],
        })
    return ok(out)


@routed(router, "GET", "/purchase/bundle/single")
def bundle_single(db: Session = Depends(get_db)) -> dict[str, Any]:
    out = []
    for sid, song in song_catalog(db).items():
        if not song.get("purchase"):
            continue
        out.append({
            "name": sid,
            "price": 100,
            "orig_price": 100,
            "items": [{"type": "single", "id": sid, "is_available": True}],
        })
    return ok(out)


@routed(router, "GET", "/purchase/bundle/bundle")
def bundle_bundle() -> dict[str, Any]:
    return ok([])


# ---------------------------------------------------------------- purchases

@routed(router, "POST", "/purchase/me/pack")
def buy_pack(
    pack_id: str = Form(default=""),
    single_id: str = Form(default=""),
    is_ticket: str = Form(default="false"),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sku = pack_id or single_id
    if not sku:
        raise ApiError(501, "no item given")
    _record(db, u, sku, "pack" if pack_id else "single")
    return ok({"user_id": u.id, "ticket": int(u.ticket or 0)})


@routed(router, "POST", "/purchase/me/item")
def buy_item(
    item_id: str = Form(...),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _record(db, u, item_id, "item")
    return ok({"user_id": u.id, "ticket": int(u.ticket or 0), "item_id": item_id})


@routed(router, "POST", "/purchase/me/ticket")
def buy_ticket(
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    return ok({"user_id": u.id, "ticket": int(u.ticket or 0)})


@routed(router, "POST", "/purchase/me/ticket/restore")
def restore_ticket(
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    return ok({"user_id": u.id, "ticket": int(u.ticket or 0)})


@routed(router, "POST", "/purchase/me/redeem")
def redeem(
    code: str = Form(...),
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    code = code.strip()
    if not _FRAG_CODE.match(code):
        raise ApiError(504, "invalid code")
    if code in _USED_CODES:
        raise ApiError(505, "code already used")
    _USED_CODES.add(code)
    return ok({"coupon": code})


@routed(router, "POST", "/purchase/me/stamina/fragment")
def stamina_fragment(
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    now = now_ms()
    if int(u.next_fragstam_ts or 0) > now:
        raise ApiError(905, "please wait 24 hours")
    u.stamina = STAMINA_MAX
    u.max_stamina_ts = 0
    u.next_fragstam_ts = now + FRAG_STAMINA_COOLDOWN_MS
    db.add(u)
    db.commit()
    return ok({"user_id": u.id, "stamina": u.stamina,
               "max_stamina_ts": int(u.max_stamina_ts or 0),
               "next_fragstam_ts": int(u.next_fragstam_ts or 0)})


@routed(router, "POST", "/purchase/me/friend/fragment")
def friend_fragment(
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    u.max_friend = int(u.max_friend or 50) + 5
    db.add(u)
    db.commit()
    return ok({"user_id": u.id, "max_friend": int(u.max_friend)})


@routed(router, "POST", "/purchase/paymentlink")
def payment_link(
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    """Official payment link flow is unverified — private server returns an
    empty link and treats every pack as unlocked."""
    return ok({"user_id": u.id, "url": ""})
