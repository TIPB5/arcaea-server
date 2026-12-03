"""Game services routes (protocol §1.10, §1.11, §1.12, §1.13).

GET  game/content_bundle — empty hot-update chain (no content bundles served)
GET  game/info           — system constants
GET  featurestatus/me/   — every feature enabled
POST applog/me/log       — accepted and discarded
POST multiplayer/me/*    — Link Play stubs (error 151)
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from . import ApiError, make_router, now_ms, ok, require_user, routed, user_dep

router = make_router()

FEATURES: tuple[str, ...] = (
    "paymentlink", "if-demo-popup", "linkplay", "world_mode",
    "course_mode", "beyond", "pack_limit", "finale",
)

LEVEL_EXP_STEP = 25000
MAX_STAMINA = 12
STAMINA_RECOVER_TICK = 300       # seconds per stamina point


# ------------------------------------------------------------ content bundle

@routed(router, "GET", "/game/content_bundle")
def content_bundle() -> dict[str, Any]:
    """No hot updates: an empty orderedResults chain (protocol §7)."""
    return ok({"orderedResults": []})


@routed(router, "GET", "/game/info")
def game_info() -> dict[str, Any]:
    return ok({
        "max_stamina": MAX_STAMINA,
        "stamina_recover_tick": STAMINA_RECOVER_TICK,
        "core_exp": LEVEL_EXP_STEP,
        "curr_ts": now_ms(),
        "level_steps": [{"level": lv, "level_exp": lv * LEVEL_EXP_STEP}
                        for lv in range(1, 21)],
        "world_ranking_enabled": False,
        "is_byd_chapter_unlocked": True,
    })


# ----------------------------------------------------------- feature status

@routed(router, "GET", "/featurestatus/me/")
def feature_status(
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    """All features enabled.  (Exact payload shape is unverified — see report.)"""
    return ok([{"feature": name, "metadata": [], "enabled": True}
               for name in FEATURES])


# ------------------------------------------------------------------ applog

@routed(router, "POST", "/applog/me/log")
def applog(
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    return ok({})


# ------------------------------------------------------------- multiplayer

@routed(router, "POST", "/multiplayer/me/room/join/{room_code}")
@routed(router, "POST", "/multiplayer/me/room/{room_code}/invite")
def multiplayer_room_stub(
    room_code: str,
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    """Link Play HTTP layer is not replicated (needs the UDP linkplay server)."""
    raise ApiError(151, "multiplayer is not available")


@routed(router, "POST", "/multiplayer/me/room/create")
@routed(router, "POST", "/multiplayer/me/room/status")
@routed(router, "POST", "/multiplayer/me/update")
@routed(router, "POST", "/multiplayer/me/matchmaking/join/")
@routed(router, "POST", "/multiplayer/me/matchmaking/status/")
@routed(router, "POST", "/multiplayer/me/matchmaking/leave/")
def multiplayer_stub(
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    raise ApiError(151, "multiplayer is not available")
