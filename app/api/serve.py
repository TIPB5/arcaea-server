"""Song download + realtime song catalogue routes (protocol §6, §7).

GET serve/download/me/song?sid=<id>&url=true|false — URL/checksum manifest
GET /download/<song_id>/<file_name>?t=<token>     — one-time-token file fetch
GET songs/songlist | songs/packlist | songs/unlocks — server-managed catalogue
    (data/baseline/*.json merged with ContentEntry rows)

File layout: ``settings.song_storage/<song_id>/<file>`` with the whitelisted
names 0..4.aff, base.ogg, 3.ogg, video.mp4, video_audio.ogg, video_720.mp4,
video_1080.mp4.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi import Depends, Header, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import User
from . import (ApiError, load_baseline, make_router, md5_file, ok,
               pack_catalog, require_user, routed, song_catalog, unlocks_catalog,
               user_dep)

router = make_router()

ALLOWED_FILES: frozenset[str] = frozenset({
    "0.aff", "1.aff", "2.aff", "3.aff", "4.aff",
    "base.ogg", "3.ogg",
    "video.mp4", "video_audio.ogg", "video_720.mp4", "video_1080.mp4",
})
CHART_FILES: tuple[str, ...] = ("0.aff", "1.aff", "2.aff", "3.aff", "4.aff")
AUDIO_FILES: tuple[str, ...] = ("base.ogg", "3.ogg")
EXTRA_FILES: tuple[str, ...] = ("video.mp4", "video_audio.ogg",
                                "video_720.mp4", "video_1080.mp4")

DOWNLOAD_TOKEN_TTL = 600          # seconds a ?t= token stays valid
DOWNLOAD_TIMES_LIMIT = 3000       # per-token unused guard (protocol §6)

# token -> {"song_id", "file", "exp"}
_DOWNLOAD_TOKENS: dict[str, dict[str, Any]] = {}
_CHECKSUM_CACHE: dict[tuple[str, int, int], str] = {}


def _song_dir(song_id: str) -> Path:
    return Path(settings.song_storage) / song_id


def _checksum(path: Path) -> str:
    st = path.stat()
    key = (str(path), int(st.st_mtime), int(st.st_size))
    if key not in _CHECKSUM_CACHE:
        _CHECKSUM_CACHE[key] = md5_file(path)
    return _CHECKSUM_CACHE[key]


def _issue_download_token(song_id: str, file_name: str) -> str:
    import secrets
    tok = secrets.token_hex(16)
    _DOWNLOAD_TOKENS[tok] = {"song_id": song_id, "file": file_name,
                             "exp": time.time() + DOWNLOAD_TOKEN_TTL}
    return tok


def _file_entry(song_id: str, file_name: str, with_url: bool) -> dict[str, Any] | None:
    path = _song_dir(song_id) / file_name
    if not path.is_file():
        return None
    entry: dict[str, Any] = {"checksum": _checksum(path)}
    if with_url:
        token = _issue_download_token(song_id, file_name)
        entry["url"] = (f"{settings.base_url}/download/{song_id}/{file_name}"
                        f"?t={token}")
    return entry


def _song_manifest(song_id: str, with_url: bool) -> dict[str, Any] | None:
    if not _song_dir(song_id).is_dir():
        return None
    audio: dict[str, Any] = {}
    base = _file_entry(song_id, "base.ogg", with_url)
    if base is not None:
        audio.update(base)                    # checksum + url at top level
    alt = _file_entry(song_id, "3.ogg", with_url)
    if alt is not None:
        audio["3"] = alt
    chart: dict[str, Any] = {}
    for fname in CHART_FILES:
        diff = fname.split(".")[0]
        entry = _file_entry(song_id, fname, with_url)
        if entry is not None:
            chart[diff] = entry
    additional: list[dict[str, Any]] = []
    for fname in EXTRA_FILES:
        entry = _file_entry(song_id, fname, with_url)
        if entry is not None:
            entry["file_name"] = fname
            additional.append(entry)
    if not audio and not chart:
        return None
    return {"audio": audio, "chart": chart, "additional_files": additional}


def _stored_song_ids() -> list[str]:
    root = Path(settings.song_storage)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


# -------------------------------------------------------------- manifest

@routed(router, "GET", "/serve/download/me/song")
def download_manifest(
    sid: list[str] | None = Query(default=None),
    url: bool = Query(default=True),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ids = [s for s in (sid or []) if s] or _stored_song_ids()
    value: dict[str, Any] = {}
    for song_id in ids:
        manifest = _song_manifest(song_id, with_url=url)
        if manifest is not None:
            value[song_id] = manifest
    return ok(value)


@routed(router, "GET", "/download/{song_id}/{file_name}")
def download_file(
    song_id: str,
    file_name: str,
    t: str = Query(default=""),
) -> Any:
    rec = _DOWNLOAD_TOKENS.pop(t, None) if t else None      # one-time
    if rec is None or rec["song_id"] != song_id or rec["file"] != file_name:
        raise ApiError(903, "invalid download token", status=403)
    if rec["exp"] < time.time():
        raise ApiError(903, "download token expired", status=403)
    if file_name not in ALLOWED_FILES:
        raise ApiError(9801, "illegal file name", status=404)
    path = _song_dir(song_id) / file_name
    if not path.is_file():
        raise ApiError(9801, "file not found", status=404)
    return FileResponse(path, filename=file_name)


# ------------------------------------------------- realtime song catalogues

@routed(router, "GET", "/songs/songlist")
def songs_songlist(db: Session = Depends(get_db)) -> Any:
    return {"songs": list(song_catalog(db).values())}


@routed(router, "GET", "/songs/packlist")
def songs_packlist(db: Session = Depends(get_db)) -> Any:
    return {"packs": pack_catalog(db)}


@routed(router, "GET", "/songs/unlocks")
def songs_unlocks(db: Session = Depends(get_db)) -> Any:
    return unlocks_catalog(db)
