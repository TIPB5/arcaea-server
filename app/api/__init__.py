"""Shared plumbing for the client-facing game API layer (:mod:`app.api`).

Everything the route modules need lives here:

* ``ok()`` / ``ApiError`` — the response envelope ``{"success": true, "value": T}``
  and the error envelope ``{"success": false, "error_code": N, "extra": "..."}``
  (protocol §0.3/§0.4).
* ``make_router()`` / ``routed()`` — routers whose handlers may raise
  ``ApiError``; every route is registered twice (bare path and
  ``/{api_prefix}/...``) so any client obfuscation prefix hits the same handler
  (protocol §0.1).
* ``require_user()`` — Bearer-token authentication (error code -4 on failure).
* Dict builders for the big payloads: ``user_dict`` (``user/me``),
  ``friend_dict``, score entries, character stats.
* Asset catalogue access (``data/baseline/*.json`` merged with the
  ``ContentEntry`` table) for songlist / packlist / unlocks / maps and chart
  constants.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import (ContentEntry, Friendship, Present, Purchase, Score, Token,
                      User, WorldProgress)
from .. import ptt as ptt_mod

__all__ = [
    "ApiError", "ArcaeaRoute", "make_router", "routed", "ok",
    "require_user", "user_dep", "now_ms", "dt_ms", "jload", "jdump",
    "user_dict", "friend_dict", "character_dict", "score_entry_dict",
    "recent_score_dicts", "best_clear_type", "recompute_ptt", "user_map_dict",
    "load_baseline", "song_catalog", "pack_catalog", "unlocks_catalog",
    "map_catalog", "chart_constant", "song_name",
]


# ---------------------------------------------------------------- envelope

class ApiError(Exception):
    """Protocol-level error: rendered as the ``{success:false,...}`` envelope."""

    def __init__(self, code: int, extra: Any = "", status: int = 200) -> None:
        super().__init__(f"error_code={code}")
        self.code = code
        self.extra = extra
        self.status = status

    def payload(self) -> dict:
        return {"success": False, "error_code": self.code, "extra": self.extra}


class ArcaeaRoute(APIRoute):
    """APIRoute that renders ApiError / HTTPException as the game envelope."""

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> JSONResponse | Any:
            try:
                return await original(request)
            except ApiError as e:
                return JSONResponse(status_code=e.status, content=e.payload())
            except HTTPException as e:
                code = {401: -4, 403: 403, 404: 404}.get(e.status_code, 400)
                return JSONResponse(status_code=200,
                                    content={"success": False, "error_code": code,
                                             "extra": str(e.detail)})
            except Exception as e:  # noqa: BLE001 — keep the client talking
                return JSONResponse(
                    status_code=200,
                    content={"success": False, "error_code": 500, "extra": str(e)},
                )

        return handler


def make_router() -> APIRouter:
    return APIRouter(route_class=ArcaeaRoute)


def routed(router: APIRouter, method: str, path: str, **kwargs: Any) -> Callable:
    """Register one handler under the bare path *and* a prefixed variant.

    The prefix uses the ``:path`` convertor so *any* obfuscation prefix depth
    hits the same handler — e.g. ``/brieflywingtip/41/auth/login`` (7.0/7.1,
    two segments) or ``/steeptennis/40/...`` (6.x) or ``/`` (bare).
    Bare paths are registered first so exact routes win over prefix wildcards.
    """

    def deco(fn: Callable) -> Callable:
        p = path if path.startswith("/") else "/" + path
        bare = [p]
        if p != "/" and p.endswith("/"):
            bare.append(p.rstrip("/"))
        for variant in bare:
            router.add_api_route(variant, fn, methods=[method.upper()], **kwargs)
        for variant in list(bare):
            router.add_api_route("/{api_prefix:path}" + variant, fn,
                                 methods=[method.upper()], **kwargs)
        return fn

    return deco


def ok(value: Any) -> dict:
    return {"success": True, "value": value}


# ---------------------------------------------------------------- time / json

def now_ms() -> int:
    return int(time.time() * 1000)


def dt_ms(dt: datetime | None) -> int:
    if dt is None:
        return now_ms()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def jload(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def jdump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


# ---------------------------------------------------------------- auth

def require_user(db: Session, authorization: str | None) -> User:
    """Bearer-token auth; any failure is protocol error code -4."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ApiError(-4, "missing bearer token")
    tok = authorization.split(" ", 1)[1].strip()
    row = db.query(Token).filter(Token.token == tok).first()
    if row is None:
        raise ApiError(-4, "invalid token")
    exp = row.expires_at
    if exp is not None:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < datetime.now(timezone.utc):
            raise ApiError(-4, "token expired")
    return row.user


def user_dep(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    return require_user(db, authorization)


# ---------------------------------------------------------------- characters

_CHAR_NAMES: dict[int, str] = {
    0: "Hikari", 1: "Tairitsu", 2: "Kou", 3: "Sapphire", 4: "Hikari (Fracture)",
    5: "Tairitsu (Fracture)", 6: "Ayu", 7: "Ilith", 8: "Eto", 9: "Luna", 10: "Yume",
    11: "Kanae", 12: "Ayu (Summer)", 13: "Hikari (Summer)", 14: "Tairitsu (Summer)",
    15: "Kou (Lantern)", 16: "Sapphire (Lantern)", 17: "Hikari & Fisica",
    18: "Tairitsu & Disc", 19: "Maya", 20: "Kanae (Awakened)", 21: "Insight",
    22: "Kozetsu", 55: "Shirabe",
}


def character_dict(char_id: int, *, uncap: bool = False,
                   level: int = 1, exp: float = 0.0) -> dict:
    """One ``character_stats`` entry (protocol §1.2)."""
    return {
        "character_id": char_id,
        "name": _CHAR_NAMES.get(char_id, f"Character {char_id}"),
        "is_uncapped": bool(uncap),
        "is_uncapped_override": False,
        "uncap_cores": [{"type": "core", "id": "core_generic", "amount": 5,
                         "core_type": "core_generic"}],
        "skill_id": "gauge_easy" if char_id == 0 else "frag_100",
        "skill_id_uncap": None,
        "skill_unlock_level": 1,
        "skill_requires_uncap": False,
        "frag": 50.0, "prog": 50.0, "overdrive": 50.0,
        "level": level, "exp": float(exp), "level_exp": 25000, "max_level": 20,
    }


# ---------------------------------------------------------------- scores

def best_clear_type(db: Session, user_id: int, song_id: str, difficulty: int) -> int:
    best = (db.query(Score.clear_type)
            .filter(Score.user_id == user_id, Score.song_id == song_id,
                    Score.rating_class == difficulty)
            .order_by(Score.clear_type.desc())
            .limit(1).scalar())
    return int(best or 0)


def score_entry_dict(db: Session, user: User, s: Score, *, rank: int | None = None) -> dict:
    """Leaderboard / recent_score entry (protocol §8.1 / §8.2)."""
    out = {
        "rating": round(float(s.rating), 2),
        "modifier": int(s.modifier or 0),
        "time_played": dt_ms(s.played_at),
        "health": int(s.health if s.health is not None else -1),
        "clear_type": int(s.clear_type or 0),
        "miss_count": int(s.lost or 0),
        "near_count": int(s.far or 0),
        "perfect_count": int(s.pure or 0),
        "shiny_perfect_count": int(s.shiny_pure or 0),
        "score": int(s.score),
        "difficulty": int(s.rating_class),
        "song_id": s.song_id,
        "song_name": song_name(db, s.song_id),
        "best_clear_type": best_clear_type(db, user.id, s.song_id, s.rating_class),
    }
    if rank is not None:
        out.update({
            "user_id": user.id,
            "name": user.name,
            "is_skill_sealed": bool(user.is_skill_sealed),
            "is_char_uncapped": False,
            "character": int(user.character or 0),
            "rank": rank,
        })
    return out


def recent_score_dicts(db: Session, user: User, limit: int = 3) -> list[dict]:
    rows = (db.query(Score).filter(Score.user_id == user.id)
            .order_by(Score.played_at.desc()).limit(limit).all())
    return [score_entry_dict(db, user, s) for s in rows]


def recompute_ptt(db: Session, user: User) -> float:
    """Best-per-chart ratings -> PTT; stored on user.ptt.

    legacy (default, ARCAEA_PTT_MODE=legacy): (best30 + recent10) / 40 where
    recent10 = the account's last 10 plays by time.
    modern (ARCAEA_PTT_MODE=modern): 7.0+ (best50 + best10) / 60.
    """
    rows = (db.query(Score.song_id, Score.rating_class, Score.rating, Score.played_at)
            .filter(Score.user_id == user.id).all())
    best: dict[tuple[str, int], float] = {}
    for song_id, rating_class, rating, _played in rows:
        key = (song_id, int(rating_class))
        r = float(rating or 0.0)
        if key not in best or r > best[key]:
            best[key] = r
    if getattr(settings, "ptt_mode", "legacy") == "modern":
        value = ptt_mod.compute_ptt(list(best.values()))
    else:
        recent_rows = sorted(rows, key=lambda t: dt_ms(t.played_at), reverse=True)[:10]
        recent = [float(r or 0.0) for _s, _c, r, _p in recent_rows]
        value = ptt_mod.compute_ptt_legacy(list(best.values()), recent)
    user.ptt = value
    db.add(user)
    db.commit()
    return value


# ---------------------------------------------------------------- friends

def friend_dict(db: Session, viewer: User, friend: User) -> dict:
    """One friend entry (protocol §8.1)."""
    mutual = (db.query(Friendship)
              .filter(Friendship.user_id == friend.id, Friendship.friend_id == viewer.id)
              .first() is not None)
    rating = -1 if friend.is_hide_rating else ptt_mod.wire_rating(friend.ptt or 0.0)
    out = {
        "is_mutual": bool(mutual),
        "is_char_uncapped_override": False,
        "is_char_uncapped": False,
        "is_skill_sealed": bool(friend.is_skill_sealed),
        "rating": rating,
        "join_date": dt_ms(friend.created_at),
        "character": int(friend.character or 0),
        "recent_score": recent_score_dicts(db, friend, 3),
        "name": friend.name,
        "user_id": friend.id,
        "is_profile_public": bool(friend.is_profile_public),
    }
    if friend.is_profile_public:
        out["custom_banner"] = friend.custom_banner or ""
    return out


# ---------------------------------------------------------------- user dict

def _user_maps(db: Session, user: User) -> list[dict]:
    ids: list[str] = []
    if user.current_map:
        ids.append(user.current_map)
    for wp in (db.query(WorldProgress).filter(WorldProgress.user_id == user.id)
               .order_by(WorldProgress.updated_at.desc()).all()):
        if wp.map_id not in ids:
            ids.append(wp.map_id)
    return [user_map_dict(db, user, mid) for mid in ids]


def user_map_dict(db: Session, user: User, map_id: str) -> dict:
    """One UserMap (Map.to_dict + user progress, protocol §5)."""
    maps = map_catalog(db)
    wp = (db.query(WorldProgress)
          .filter(WorldProgress.user_id == user.id, WorldProgress.map_id == map_id)
          .first())
    base = dict(maps.get(map_id) or _map_skeleton(map_id))
    base.update({
        "map_id": map_id,
        "user_id": user.id,
        "curr_position": int(wp.current_step) if wp else 0,
        "curr_capture": 0.0,
        "prev_position": int(wp.current_step) if wp else 0,
        "prev_capture": 0.0,
        "is_locked": bool(wp.is_completed) if wp else False,
        "beyond_health": 0,
    })
    return base


def _map_skeleton(map_id: str) -> dict:
    return {
        "map_id": map_id, "is_legacy": False, "is_beyond": False,
        "is_breached": False, "beyond_health": 0,
        "character_affinity": [], "affinity_multiplier": [],
        "chapter": 1, "available_from": 0, "available_to": 0,
        "is_repeatable": True, "require_id": None, "require_type": None,
        "require_value": None, "coordinate": "", "custom_bg": None,
        "stamina_cost": 2, "steps": [], "rewards": [],
    }


def user_dict(db: Session, user: User) -> dict:
    """Full ``user/me`` payload (protocol §1.2)."""
    owned = [int(c) for c in jload(user.owned_characters, [0, 1])]
    uncapped = {int(c) for c in jload(user.uncapped_characters, [])}
    purchased = [p.sku for p in db.query(Purchase)
                 .filter(Purchase.user_id == user.id,
                         Purchase.kind.in_(("pack", "bundle"))).all()]
    # 全曲包直接解锁：曲库目录里的包一律视为已拥有（保留购买记录兼容）
    catalog = [str(p.get("id") or p.get("name") or "") for p in pack_catalog(db)]
    packs = sorted({s for s in purchased if s} | {c for c in catalog if c})
    singles = [p.sku for p in db.query(Purchase)
               .filter(Purchase.user_id == user.id, Purchase.kind == "single").all()]
    return {
        "is_aprilfools": False,
        "curr_available_maps": _user_maps(db, user),
        "character_stats": [character_dict(c, uncap=c in uncapped) for c in owned],
        "friends": [friend_dict(db, user, f) for f in _friends_of(db, user)],
        "settings": {
            "favorite_character": int(user.favorite_character or -1),
            "is_hide_rating": bool(user.is_hide_rating),
            "max_stamina_notification_enabled": bool(user.max_stamina_notification_enabled),
            "mp_notification_enabled": bool(user.mp_notification_enabled),
            "is_allow_marketing_email": bool(user.is_allow_marketing_email),
        },
        "user_id": user.id,
        "name": user.name,
        "user_code": user.usercode,
        "display_name": user.name,
        "ticket": int(user.ticket or 0),
        "character": int(user.character or 0),
        "is_locked_name_duplicate": False,
        "is_skill_sealed": bool(user.is_skill_sealed),
        "current_map": user.current_map or "",
        "prog_boost": int(user.prog_boost or 0),
        "beyond_boost_gauge": float(user.beyond_boost_gauge or 0.0),
        "kanae_stored_prog": float(user.kanae_stored_prog or 0.0),
        "next_fragstam_ts": int(user.next_fragstam_ts or 0),
        "max_stamina_ts": int(user.max_stamina_ts or 0),
        "stamina": int(user.stamina if user.stamina is not None else 12),
        "world_unlocks": jload(user.world_unlocks, []),
        "world_songs": jload(user.world_songs, []),
        "singles": singles,
        "packs": packs,
        "characters": owned,
        "cores": jload(user.owned_cores,
                       [{"core_type": "core_generic", "amount": 5}]),
        "recent_score": recent_score_dicts(db, user, 3),
        "max_friend": int(user.max_friend or 50),
        "rating": ptt_mod.wire_rating(user.ptt or 0.0),
        "join_date": dt_ms(user.created_at),
        "global_rank": 0,
        "country": "",
        "course_banners": ["course_banner_1"],
        "world_mode_locked_end_ts": -1,
        "locked_char_ids": [],
        "user_missions": jload(user.user_missions, []),
        "pick_ticket": int(user.pick_ticket or 0),
        "custom_banner": user.custom_banner or "",
        "insight_state": int(user.insight_state or 0),
        "has_email": bool(user.email),
        "is_profile_public": bool(user.is_profile_public),
        "showcase_characters": jload(user.showcase_characters, [-1, -1, -1]),
    }


def _friends_of(db: Session, user: User) -> list[User]:
    ids = [r.friend_id for r in db.query(Friendship)
           .filter(Friendship.user_id == user.id).all()]
    if not ids:
        return []
    users = db.query(User).filter(User.id.in_(ids)).all()
    users.sort(key=lambda u: dt_ms(u.created_at), reverse=True)
    return users


# ---------------------------------------------------------------- catalogues

def _baseline_dir() -> Path:
    for cand in (Path(settings.data_dir) / "baseline", Path("data") / "baseline"):
        if cand.is_dir():
            return cand
    return Path(settings.data_dir) / "baseline"


def load_baseline(name: str, default: Any) -> Any:
    """Load ``data/baseline/<name>.json`` if present, else the default."""
    for cand in (_baseline_dir() / f"{name}.json",
                 Path("data") / "baseline" / f"{name}.json"):
        if cand.is_file():
            try:
                return json.loads(cand.read_text(encoding="utf-8"))
            except Exception:
                return default
    return default


def _merge_catalog(db: Session, kind: str, base_items: list, key: str) -> dict:
    out: dict[str, dict] = {}
    for item in base_items:
        k = str(item.get(key, "")) if isinstance(item, dict) else ""
        if k:
            out[k] = item
    for row in db.query(ContentEntry).filter(ContentEntry.kind == kind).all():
        try:
            entry = json.loads(row.payload)
        except Exception:
            continue
        if row.enabled:
            out[str(row.entry_id)] = entry
        else:
            out.pop(str(row.entry_id), None)
    return out


def song_catalog(db: Session) -> dict[str, dict]:
    base = load_baseline("songlist", {"songs": []})
    items = base.get("songs", []) if isinstance(base, dict) else []
    return _merge_catalog(db, "song", items, "id")


def pack_catalog(db: Session) -> list[dict]:
    base = load_baseline("packlist", {"packs": []})
    items = base.get("packs", []) if isinstance(base, dict) else []
    merged = _merge_catalog(db, "pack", items, "id")
    return list(merged.values())


def unlocks_catalog(db: Session) -> Any:
    base = load_baseline("unlocks", {"unlocks": []})
    merged = _merge_catalog(db, "unlock",
                            base.get("unlocks", []) if isinstance(base, dict) else [],
                            "unlock_key")
    if isinstance(base, dict):
        out = dict(base)
        out["unlocks"] = list(merged.values())
        return out
    return list(merged.values())


def map_catalog(db: Session) -> dict[str, dict]:
    base = load_baseline("maps", {"maps": []})
    items = base.get("maps", []) if isinstance(base, dict) else []
    return _merge_catalog(db, "map", items, "map_id")


def song_name(db: Session, song_id: str) -> str:
    song = song_catalog(db).get(song_id) or {}
    return str(song.get("name") or song.get("title") or song_id)


def chart_constant(db: Session, song_id: str, difficulty: int) -> float:
    """Chart constant for rating math: baseline songlist ``constant`` (or the
    display ``rating`` as fallback) for the given ratingClass."""
    song = song_catalog(db).get(song_id)
    if not song:
        return 0.0
    for d in song.get("difficulties") or []:
        try:
            if int(d.get("ratingClass", -1)) == int(difficulty):
                if "constant" in d:
                    return float(d["constant"])
                return float(d.get("rating", 0))
        except (TypeError, ValueError):
            continue
    return 0.0


# ---------------------------------------------------------------- sql helpers

def md5_text(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ensure_columns() -> None:
    """Dev nicety: ALTER TABLE-in any model column a pre-existing SQLite DB is
    missing (create_all never adds columns to an existing table)."""
    try:
        from sqlalchemy import inspect as sa_inspect, text
        from ..db import engine
        from .. import models
        insp = sa_inspect(engine)
        for table in (models.User.__table__, models.Score.__table__):
            if not insp.has_table(table.name):
                continue
            existing = {c["name"] for c in insp.get_columns(table.name)}
            missing = [c for c in table.columns if c.name not in existing]
            if not missing:
                continue
            with engine.begin() as conn:
                for col in missing:
                    ctype = col.type.compile(engine.dialect)
                    conn.execute(text(
                        f"ALTER TABLE {table.name} ADD COLUMN {col.name} {ctype}"))
    except Exception:
        pass


_ensure_columns()
