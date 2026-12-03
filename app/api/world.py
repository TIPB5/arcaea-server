"""World mode / mission / present / 7.x unlock routes (protocol §1.5, §1.7, §1.11).

GET  world/map/me            — all map progress
POST world/map/me            — enter a map (form map_id)
GET  world/map/me/<map_id>   — one map in full
POST mission/me/clear|claim  — mission ids in free-form mission_1..N keys
GET  present/me              — unclaimed presents
POST present/me/claim/<id>   — claim one present
POST insight/me/complete/<pack>  — Insight story completion (7.x)
POST unlock/me/awaken_maya | konzetsu_saya | konzetsu_insight (7.x)
GET  finale/progress, POST finale/finale_start | finale/finale_end (7.x stubs)
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Form, Header, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Present, User, WorldProgress
from . import (ApiError, character_dict, jdump, jload, make_router, ok,
               require_user, routed, user_dict, user_map_dict)

router = make_router()


def _uncapped(user: User) -> list[int]:
    return [int(c) for c in jload(user.uncapped_characters, [])]


def _char_array(user: User) -> list[dict]:
    owned = [int(c) for c in jload(user.owned_characters, [0, 1])]
    uncap = _uncapped(user)
    return [character_dict(c, uncap=c in uncap) for c in owned]


async def _mission_ids(request: Request) -> list[tuple[str, str]]:
    """Collect free-form ``mission_<n>`` form keys -> [(request_id, mission_id)]."""
    form = await request.form()
    out: list[tuple[str, str]] = []
    for key in form.keys():
        if key.startswith("mission"):
            out.append((key, str(form.get(key))))
    return out


# ---------------------------------------------------------------- world maps

@routed(router, "GET", "/world/map/me")
def maps_me(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok({"maps": [user_map_dict(db, user, m["map_id"])
                        for m in _map_ids(db, user)]})


def _map_ids(db: Session, user: User) -> list[dict]:
    ids: list[str] = []
    if user.current_map:
        ids.append(user.current_map)
    for wp in db.query(WorldProgress).filter(WorldProgress.user_id == user.id).all():
        if wp.map_id not in ids:
            ids.append(wp.map_id)
    return [{"map_id": i} for i in ids]


@routed(router, "POST", "/world/map/me")
def map_enter(
    map_id: str = Form(...),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    wp = (db.query(WorldProgress)
          .filter(WorldProgress.user_id == user.id, WorldProgress.map_id == map_id)
          .first())
    if wp is None:
        wp = WorldProgress(user_id=user.id, map_id=map_id, current_step=0)
        db.add(wp)
    user.current_map = map_id
    db.add(user)
    db.commit()
    return ok(user_map_dict(db, user, map_id))


@routed(router, "GET", "/world/map/me/{map_id}")
def map_get(
    map_id: str,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok(user_map_dict(db, user, map_id))


# ------------------------------------------------------------------ missions

@routed(router, "POST", "/mission/me/clear")
async def mission_clear(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    missions = [{"mission_id": mid, "status": 1, "request_id": rid}
                for rid, mid in await _mission_ids(request)]
    return ok({"missions": missions})


@routed(router, "POST", "/mission/me/claim")
async def mission_claim(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    missions = []
    for rid, mid in await _mission_ids(request):
        missions.append({
            "mission_id": mid,
            "status": 2,
            "request_id": rid,
            "items": [{"item_id": "core_generic", "type": "core", "amount": 5}],
        })
    return ok({"missions": missions, "user": user_dict(db, user)})


# ------------------------------------------------------------------- presents

def _present_dict(p: Present) -> dict:
    return {
        "present_id": p.id,
        "expire_ts": 0,
        "description": f"{p.kind}:{p.item_id}",
        "items": [{"item_id": p.item_id or "core_generic",
                   "type": p.kind or "item",
                   "amount": int(p.amount or 1)}],
    }


@routed(router, "GET", "/present/me")
def present_list(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    rows = (db.query(Present)
            .filter(Present.user_id == user.id, Present.claimed.is_(False))
            .order_by(Present.created_at.desc()).all())
    return ok({"presents": [_present_dict(p) for p in rows]})


@routed(router, "POST", "/present/me/claim/{present_id}")
def present_claim(
    present_id: str,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    try:
        pid = int(present_id)
    except ValueError:
        raise ApiError(501, "present not found")
    p = (db.query(Present)
         .filter(Present.id == pid, Present.user_id == user.id,
                 Present.claimed.is_(False))
         .first())
    if p is None:
        raise ApiError(501, "present not found")
    p.claimed = True
    db.add(p)
    db.commit()
    return ok({"items": _present_dict(p)["items"], "user": user_dict(db, user)})


# ------------------------------------------------------------- 7.x unlocks

@routed(router, "POST", "/insight/me/complete/{pack_id}")
def insight_complete(
    pack_id: str,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    user.insight_state = 3   # skill active
    db.add(user)
    db.commit()
    return ok({"insight_state": user.insight_state})


@routed(router, "POST", "/unlock/me/awaken_maya")
def awaken_maya(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    uncap = _uncapped(user)
    if 19 not in uncap:                      # Maya
        uncap.append(19)
    user.uncapped_characters = jdump(uncap)
    db.add(user)
    db.commit()
    return ok({"user_id": user.id,
               "updated_characters": [character_dict(19, uncap=True)]})


@routed(router, "POST", "/unlock/me/konzetsu_saya")
def konzetsu_saya(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok({"characters": _char_array(user)})


@routed(router, "POST", "/unlock/me/konzetsu_insight")
def konzetsu_insight(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok({"characters": _char_array(user)})


# --------------------------------------------------------- finale (7.x stubs)

@routed(router, "GET", "/finale/progress")
def finale_progress(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    require_user(db, authorization)
    return ok({"percentage": 100000})


@routed(router, "POST", "/finale/finale_start")
@routed(router, "POST", "/finale/finale_end")
def finale_marker(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    require_user(db, authorization)
    return ok({})
