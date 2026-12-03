"""User routes (protocol §1.2, §1.3, §4).

GET  user/me                      — full user payload
GET  user/me/save                 — cloud save download (error 9905 if empty)
POST user/me/save                 — cloud save upload, 8x (*_data, *_checksum)
POST user/me/profile              — profile card (showcase / banner / public)
POST user/me/character            — switch active partner
POST user/me/character/<id>/toggle_uncap | uncap | exp
POST user/me/world_unlock         — world-mode unlock entry (full user dict)
POST user/me/toggle_invasion      — Insight invasion toggle (7.x)
POST user/me/setting/<arg>        — one setting (full user dict)
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Form, Header, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from . import (ApiError, character_dict, dt_ms, jdump, jload, make_router, now_ms,
               ok, require_user, routed, user_dict)

router = make_router()

# the 8 cloud-save blobs (protocol §4.1)
SAVE_GROUPS: tuple[str, ...] = (
    "scores", "clearlamps", "clearedsongs", "unlocklist",
    "installid", "devicemodelname", "story", "finalestate",
)

SETTING_KEYS: dict[str, str] = {
    "mp_notification_enabled": "mp_notification_enabled",
    "is_hide_rating": "is_hide_rating",
    "favorite_character": "favorite_character",
    "is_allow_marketing_email": "is_allow_marketing_email",
    "max_stamina_notification_enabled": "max_stamina_notification_enabled",
}


def _save_wrapped(raw: str | None) -> Any:
    """``{"": [...]}`` / ``{"val": ...}`` wrapper; falls back to {"val": raw}."""
    if raw is None:
        return {"val": ""}
    parsed = jload(raw, None)
    if isinstance(parsed, (dict, list)):
        return parsed
    return {"val": raw}


# ------------------------------------------------------------------ user/me

@routed(router, "GET", "/user/me")
def me(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok(user_dict(db, user))


# --------------------------------------------------------------- cloud save

@routed(router, "GET", "/user/me/save")
def save_get(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    blob = jload(user.save_blob, None)
    if not blob:
        raise ApiError(9905, "no cloud data found")
    value: dict[str, Any] = {"user_id": user.id}
    for group in SAVE_GROUPS:
        value[group] = _save_wrapped(blob.get(f"{group}_data"))
    value["version"] = {"val": 1}
    value["createdAt"] = dt_ms(user.save_updated_at)
    return ok(value)


# NOTE: FastAPI cannot type free-form unknown *_data keys, so the upload
# endpoint is async and reads the raw form itself.
@routed(router, "POST", "/user/me/save")
async def save_upload(
    request: Request,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    form = await request.form()
    blob: dict[str, str] = {}
    seen = 0
    for group in SAVE_GROUPS:
        data = form.get(f"{group}_data")
        if data is None:
            continue
        data = str(data)
        checksum = str(form.get(f"{group}_checksum") or "")
        if checksum:
            from . import md5_text
            if md5_text(data) != checksum.lower():
                raise ApiError(9907, f"{group} checksum mismatch")
        blob[f"{group}_data"] = data
        seen += 1
    if not seen:
        raise ApiError(9907, "no save data supplied")
    user.save_blob = jdump(blob)
    from ..models import utcnow
    user.save_updated_at = utcnow()
    db.add(user)
    db.commit()
    return ok({"user_id": user.id})


# ------------------------------------------------------------------ profile

@routed(router, "POST", "/user/me/profile")
def profile(
    is_profile_public: str = Form(default="true"),
    sc_char_1: int = Form(default=-1),
    sc_char_2: int = Form(default=-1),
    sc_char_3: int = Form(default=-1),
    banner: str = Form(default=""),
    world_unlock: str = Form(default=""),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    user.is_profile_public = is_profile_public.lower() == "true"
    user.showcase_characters = jdump([sc_char_1, sc_char_2, sc_char_3])
    if banner:
        user.custom_banner = banner
    db.add(user)
    db.commit()
    return ok({
        "is_profile_public": user.is_profile_public,
        "showcase_characters": [sc_char_1, sc_char_2, sc_char_3],
        "world_unlock": world_unlock or "",
        "custom_banner": user.custom_banner or "",
    })


# ---------------------------------------------------------------- characters

def _owned(user: User) -> list[int]:
    owned = [int(c) for c in jload(user.owned_characters, [0, 1])]
    return owned


def _uncapped(user: User) -> list[int]:
    return [int(c) for c in jload(user.uncapped_characters, [])]


def _char_array(user: User, char_id: int) -> list[dict]:
    return [character_dict(char_id, uncap=char_id in _uncapped(user))]


def _cores(user: User) -> list[dict]:
    return jload(user.owned_cores, [{"core_type": "core_generic", "amount": 5}])


@routed(router, "POST", "/user/me/character")
def character_set(
    character: int = Form(...),
    skill_sealed: str = Form(default="false"),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    user.character = int(character)
    user.is_skill_sealed = skill_sealed.lower() == "true"
    db.add(user)
    db.commit()
    return ok({"user_id": user.id, "character": user.character})


@routed(router, "POST", "/user/me/character/{character_id}/toggle_uncap")
def character_toggle_uncap(
    character_id: int,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    uncap = _uncapped(user)
    if character_id in uncap:
        uncap.remove(character_id)
    else:
        uncap.append(character_id)
    user.uncapped_characters = jdump(uncap)
    db.add(user)
    db.commit()
    return ok({"user_id": user.id, "character": _char_array(user, character_id)})


@routed(router, "POST", "/user/me/character/{character_id}/uncap")
def character_uncap(
    character_id: int,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    owned = _owned(user)
    if character_id not in owned:
        owned.append(character_id)
        user.owned_characters = jdump(owned)
    uncap = _uncapped(user)
    if character_id not in uncap:
        uncap.append(character_id)
        user.uncapped_characters = jdump(uncap)
    db.add(user)
    db.commit()
    return ok({"user_id": user.id,
               "character": _char_array(user, character_id),
               "cores": _cores(user)})


@routed(router, "POST", "/user/me/character/{character_id}/exp")
def character_exp(
    character_id: int,
    amount: int = Form(default=1),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    cores = _cores(user)
    for core in cores:
        if core.get("core_type") == "core_generic" or core.get("id") == "core_generic":
            core["amount"] = max(0, int(core.get("amount", 0)) - max(0, amount))
    user.owned_cores = jdump(cores)
    db.add(user)
    db.commit()
    return ok({"user_id": user.id,
               "character": _char_array(user, character_id),
               "cores": cores})


# -------------------------------------------------------- world unlock / 7.x

@routed(router, "POST", "/user/me/world_unlock")
def world_unlock(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    return ok(user_dict(db, user))


@routed(router, "POST", "/user/me/toggle_invasion")
def toggle_invasion(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    user.insight_state = 0 if int(user.insight_state or 0) != 0 else 3
    db.add(user)
    db.commit()
    return ok({"user_id": user.id, "insight_state": user.insight_state})


# ------------------------------------------------------------------ settings

@routed(router, "POST", "/user/me/setting/{set_arg}")
def setting_set(
    set_arg: str,
    value: str = Form(...),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    user = require_user(db, authorization)
    col = SETTING_KEYS.get(set_arg)
    if col is None:
        raise ApiError(151, f"unknown setting {set_arg}")
    if col == "favorite_character":
        setattr(user, col, int(value))
    else:
        setattr(user, col, value.lower() == "true")
    db.add(user)
    db.commit()
    return ok(user_dict(db, user))
