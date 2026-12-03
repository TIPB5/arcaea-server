"""SQLAlchemy models for the Arcaea private server."""
from datetime import datetime, timezone

from sqlalchemy import (Column, Integer, String, Float, Boolean, DateTime,
                        Text, ForeignKey, UniqueConstraint, Index)
from sqlalchemy.orm import relationship

from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    password_hash = Column(String(256), nullable=False)
    email = Column(String(128), nullable=True)
    name = Column(String(64), nullable=False, default="Player")   # display name
    usercode = Column(String(16), unique=True, nullable=False)    # friend code
    is_admin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utcnow)

    # cached rating
    ptt = Column(Float, default=0.0)

    # cloud save blob (user/me/save payload, verbatim JSON from client)
    save_blob = Column(Text, nullable=True)
    save_updated_at = Column(DateTime, nullable=True)

    # ----- client-facing game state (user/me payload) -----
    character = Column(Integer, default=0, nullable=False)          # active partner id
    is_skill_sealed = Column(Boolean, default=False)
    ticket = Column(Integer, default=0)                              # Memories
    pick_ticket = Column(Integer, default=0)
    max_friend = Column(Integer, default=50)
    stamina = Column(Integer, default=12)
    max_stamina_ts = Column(Integer, default=0)                      # ms epoch
    next_fragstam_ts = Column(Integer, default=0)                    # frag->stamina cooldown, ms
    prog_boost = Column(Integer, default=0)
    beyond_boost_gauge = Column(Float, default=0.0)                  # 7.x
    kanae_stored_prog = Column(Float, default=0.0)                   # 7.x
    current_map = Column(String(64), default="")
    insight_state = Column(Integer, default=0)                       # 7.x (0..6)
    custom_banner = Column(String(128), default="")
    is_profile_public = Column(Boolean, default=True)

    # settings (user/me/setting/<arg>)
    mp_notification_enabled = Column(Boolean, default=True)
    is_hide_rating = Column(Boolean, default=False)
    favorite_character = Column(Integer, default=-1)
    is_allow_marketing_email = Column(Boolean, default=False)
    max_stamina_notification_enabled = Column(Boolean, default=False)

    # JSON-encoded lists/dicts (kept as Text for SQLite friendliness)
    showcase_characters = Column(Text, default="[-1,-1,-1]")
    owned_characters = Column(Text, default="[0,1]")
    uncapped_characters = Column(Text, default="[]")
    owned_cores = Column(Text, default='[{"core_type":"core_generic","amount":5}]')
    user_missions = Column(Text, default="[]")
    world_unlocks = Column(Text, default="[]")
    world_songs = Column(Text, default="[]")

    tokens = relationship("Token", back_populates="user", cascade="all, delete-orphan")
    scores = relationship("Score", back_populates="user", cascade="all, delete-orphan")


class Token(Base):
    __tablename__ = "tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token = Column(String(128), unique=True, nullable=False, index=True)
    device_id = Column(String(128), nullable=True)
    created_at = Column(DateTime, default=utcnow)
    expires_at = Column(DateTime, nullable=False)

    user = relationship("User", back_populates="tokens")


class Score(Base):
    __tablename__ = "scores"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    song_id = Column(String(64), nullable=False, index=True)
    rating_class = Column(Integer, nullable=False)   # 0=PST 1=PRS 2=FTR 3=BYD 4=ETR
    score = Column(Integer, nullable=False)
    shiny_pure = Column(Integer, default=0)
    pure = Column(Integer, default=0)
    far = Column(Integer, default=0)
    lost = Column(Integer, default=0)
    max_recall = Column(Integer, default=0)
    constant = Column(Float, default=0.0)            # chart constant used
    rating = Column(Float, default=0.0)              # computed chart rating
    played_at = Column(DateTime, default=utcnow, index=True)
    is_best = Column(Boolean, default=False)

    # score submission extras (POST score/song)
    modifier = Column(Integer, default=0)
    clear_type = Column(Integer, default=0)          # 0=Lost 1=Clear 2=FC 3=PM 4=Easy 5=Hard
    health = Column(Integer, default=-1)
    song_hash = Column(String(64), nullable=True)

    user = relationship("User", back_populates="scores")

    __table_args__ = (
        Index("ix_scores_best", "user_id", "song_id", "rating_class", "score"),
    )


class Friendship(Base):
    __tablename__ = "friendships"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    friend_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "friend_id", name="uq_friend"),)


class WorldProgress(Base):
    __tablename__ = "world_progress"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    map_id = Column(String(64), nullable=False)
    current_step = Column(Integer, default=0)
    is_completed = Column(Boolean, default=False)
    unlocked_char = Column(String(64), nullable=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "map_id", name="uq_world"),)


class Purchase(Base):
    __tablename__ = "purchases"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    sku = Column(String(128), nullable=False)
    kind = Column(String(32), default="pack")     # pack / single / item / ticket / bundle
    checksum = Column(String(128), nullable=True)
    receipt = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "sku", name="uq_purchase"),)


class Present(Base):
    __tablename__ = "presents"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    kind = Column(String(32), default="item")
    item_id = Column(String(64), nullable=True)
    amount = Column(Integer, default=1)
    claimed = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utcnow)


class ContentEntry(Base):
    """Server-managed song/pack catalogue entries (for realtime updates)."""
    __tablename__ = "content_entries"

    id = Column(Integer, primary_key=True)
    kind = Column(String(16), nullable=False)        # song / pack / unlock
    entry_id = Column(String(64), nullable=False)    # song id / pack id
    payload = Column(Text, nullable=False)           # JSON entry (songlist/packlist/unlocks format)
    enabled = Column(Boolean, default=True)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (UniqueConstraint("kind", "entry_id", name="uq_content"),)
