"""Score routes (protocol §2, §3, §8).

GET  score/token        — plain-mode play token
GET  score/token/world  — world-mode play token (query params per §2.1)
GET  score/token/course — course-mode play token
POST score/song         — score submission (submission_hash anti-cheat, §2.3)
GET  score/song         — global top 20
GET  score/song/me      — window around my rank
GET  score/song/friend  — friends leaderboard

Tokens are kept in a small in-memory registry (one process, short lived) — the
anti-cheat authority is ``submission_hash``, an unknown token is accepted as a
normal-mode play so a server restart never bricks a play.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Any

from fastapi import Depends, Form, Header, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Friendship, Score, User
from .. import ptt as ptt_mod
from . import (ApiError, chart_constant, dt_ms, make_router, ok, recompute_ptt,
               require_user, routed, score_entry_dict, user_dep)

router = make_router()

MAX_SCORE = 10_000_000

# token -> {"user_id", "kind", "song_id", "difficulty"}
_PLAY_TOKENS: dict[str, dict[str, Any]] = {}


def _issue_token(user_id: int, kind: str, song_id: str | None = None,
                 difficulty: int | None = None) -> str:
    tok = secrets.token_hex(16)
    _PLAY_TOKENS[tok] = {"user_id": user_id, "kind": kind,
                         "song_id": song_id, "difficulty": difficulty}
    return tok


# ------------------------------------------------------------------ tokens

@routed(router, "GET", "/score/token")
def score_token(u: User = Depends(user_dep)) -> dict[str, Any]:
    return ok({"token": _issue_token(u.id, "normal"),
               "stamina": int(u.stamina or 12),
               "max_stamina_ts": int(u.max_stamina_ts or 0)})


@routed(router, "GET", "/score/token/world")
def score_token_world(
    song_id: str = Query(default=""),
    difficulty: int = Query(default=2),
    stamina_multiply: int = Query(default=1),
    fragment_multiply: int = Query(default=100),
    prog_boost_multiply: int = Query(default=0),
    beyond_boost_gauge_use: int = Query(default=0),
    skill_id: str = Query(default=""),
    is_skill_sealed: bool = Query(default=False),
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    play_parameters: dict[str, Any] = {}
    if skill_id:
        play_parameters[f"skill_{skill_id}"] = ["frag", "prog", "over"]
        if "insight" in skill_id:
            play_parameters["invasion_start"] = True
    value = {
        "token": _issue_token(u.id, "world", song_id or None, difficulty),
        "stamina": int(u.stamina or 12),
        "max_stamina_ts": int(u.max_stamina_ts or 0),
    }
    if play_parameters:
        value["play_parameters"] = play_parameters
    return ok(value)


@routed(router, "GET", "/score/token/course")
def score_token_course(
    course_id: str = Query(default=""),
    previous_token: str = Query(default=""),
    use_course_skip_purchase: bool = Query(default=False),
    u: User = Depends(user_dep),
) -> dict[str, Any]:
    return ok({
        "stamina": int(u.stamina or 12),
        "max_stamina_ts": int(u.max_stamina_ts or 0),
        "token": _issue_token(u.id, "course"),
        "status": "created",
    })


# ---------------------------------------------------------- score submission

def make_submission_hash(user_id: int, song_token: str, song_hash: str, song_id: str,
                         difficulty: int, score: int, shiny: int, perfect: int,
                         near: int, miss: int, health: int, modifier: int,
                         clear_type: int, combo_interval_bonus: int | None) -> str:
    """Protocol §2.3: md5(x + md5(str(user_id) + song_hash))."""
    x = (song_token + song_hash + song_id + str(difficulty) + str(score)
         + str(shiny) + str(perfect) + str(near) + str(miss) + str(health)
         + str(modifier) + str(clear_type))
    if combo_interval_bonus is not None:
        x += str(combo_interval_bonus)
    y = str(user_id) + song_hash
    inner = hashlib.md5(y.encode("utf-8")).hexdigest()
    return hashlib.md5((x + inner).encode("utf-8")).hexdigest()


@routed(router, "POST", "/score/song")
def score_submit(
    song_token: str = Form(...),
    song_hash: str = Form(...),
    song_id: str = Form(...),
    difficulty: int = Form(...),
    score: int = Form(...),
    shiny_perfect_count: int = Form(...),
    perfect_count: int = Form(...),
    near_count: int = Form(...),
    miss_count: int = Form(...),
    health: int = Form(...),
    modifier: int = Form(...),
    clear_type: int = Form(...),
    submission_hash: str = Form(...),
    beyond_gauge: int = Form(default=0),
    combo_interval_bonus: int | None = Form(default=None),
    hp_interval_bonus: int | None = Form(default=None),
    fever_bonus: int | None = Form(default=None),
    rank_bonus: int | None = Form(default=None),
    maya_gauge: int | None = Form(default=None),
    nextstage_bonus: int | None = Form(default=None),
    sp_lp_win_bonus: int | None = Form(default=None),
    highest_health: int | None = Form(default=None),
    lowest_health: int | None = Form(default=None),
    room_code: str = Form(default=""),
    room_total_score: int | None = Form(default=None),
    room_total_players: int | None = Form(default=None),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    # ---- 1. anti-cheat: submission_hash (protocol §2.3)
    expected = make_submission_hash(
        u.id, song_token, song_hash, song_id, difficulty, score,
        shiny_perfect_count, perfect_count, near_count, miss_count,
        health, modifier, clear_type, combo_interval_bonus)
    if expected != submission_hash.strip().lower():
        raise ApiError(120, "submission_hash mismatch")

    # ---- 2. score self-consistency: |1e7/(P+N+M)*(P+N/2)+shiny - score| < 5
    total_notes = perfect_count + near_count + miss_count
    if total_notes <= 0 or score < 0 or score > MAX_SCORE:
        raise ApiError(120, "impossible score")
    calc = (1e7 / total_notes) * (perfect_count + near_count / 2) + shiny_perfect_count
    if abs(calc - score) >= 5:
        raise ApiError(120, "score is not self-consistent")
    if shiny_perfect_count > perfect_count:
        raise ApiError(120, "shiny exceeds perfect")

    # ---- 3. record the play
    constant = chart_constant(db, song_id, difficulty)
    rating = ptt_mod.chart_rating(score, constant, clear_type)
    row = Score(
        user_id=u.id,
        song_id=song_id,
        rating_class=int(difficulty),
        score=int(score),
        shiny_pure=int(shiny_perfect_count),
        pure=int(perfect_count),
        far=int(near_count),
        lost=int(miss_count),
        max_recall=int(highest_health or 0),
        constant=float(constant),
        rating=float(rating),
        modifier=int(modifier),
        clear_type=int(clear_type),
        health=int(health),
        song_hash=song_hash or None,
    )
    db.add(row)
    db.flush()

    # keep is_best flags consistent for this chart
    rows = (db.query(Score).filter(Score.user_id == u.id, Score.song_id == song_id,
                                  Score.rating_class == int(difficulty)).all())
    best = max(rows, key=lambda s: (float(s.rating or 0), dt_ms(s.played_at)))
    for s in rows:
        s.is_best = (s.id == best.id)
    db.add_all(rows)

    # ---- 4. recompute PTT (7.0+ formula, rating on the wire is x1000)
    ptt_value = recompute_ptt(db, u)

    return ok({
        "user_rating": ptt_mod.wire_rating(ptt_value),
        "global_rank": 0,
        "finale_challenge_higher": False,
        "finale_play_value": 9.065,
    })


# ---------------------------------------------------------------- leaderboards

def _best_rows(db: Session, song_id: str, difficulty: int) -> list[tuple[User, Score]]:
    """Best score row per user for one chart, sorted score DESC."""
    rows = (db.query(Score).filter(Score.song_id == song_id,
                                  Score.rating_class == int(difficulty))
            .order_by(Score.score.desc(), Score.played_at.desc()).all())
    seen: set[int] = set()
    out: list[tuple[User, Score]] = []
    for s in rows:
        if s.user_id in seen:
            continue
        user = db.query(User).filter(User.id == s.user_id).first()
        if user is None:
            continue
        seen.add(s.user_id)
        out.append((user, s))
    return out


def _rank_entries(db: Session, pairs: list[tuple[User, Score]],
                  self_user: User | None) -> list[dict]:
    entries = []
    for i, (user, s) in enumerate(pairs, start=1):
        rank = -1 if (self_user and user.id == self_user.id) else i
        entries.append(score_entry_dict(db, user, s, rank=rank))
    return entries


@routed(router, "GET", "/score/song")
def score_top(
    song_id: str = Query(...),
    difficulty: int = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    pairs = _best_rows(db, song_id, difficulty)[:20]
    return ok(_rank_entries(db, pairs, None))


@routed(router, "GET", "/score/song/me")
def score_me(
    song_id: str = Query(...),
    difficulty: int = Query(...),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    pairs = _best_rows(db, song_id, difficulty)
    idx = next((i for i, (usr, _) in enumerate(pairs) if usr.id == u.id), None)
    if idx is None:
        return ok([])
    start = max(0, idx - 5)
    window = pairs[start:idx + 5]
    return ok(_rank_entries(db, window, u))


@routed(router, "GET", "/score/song/friend")
def score_friend(
    song_id: str = Query(...),
    difficulty: int = Query(...),
    u: User = Depends(user_dep),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    friend_ids = {r.friend_id for r in db.query(Friendship)
                  .filter(Friendship.user_id == u.id).all()}
    pairs = [(usr, s) for usr, s in _best_rows(db, song_id, difficulty)
             if usr.id == u.id or usr.id in friend_ids]
    pairs.sort(key=lambda p: (p[1].score, dt_ms(p[1].played_at)), reverse=True)
    return ok(_rank_entries(db, pairs[:50], u))
