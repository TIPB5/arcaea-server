"""Admin web UI + management API (users, leaderboard, content catalogue)."""
import json
import os
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User, Score, ContentEntry
from .auth import hash_password, verify_password

router = APIRouter(prefix="/admin")


# ---------- session (simple cookie) ----------
_sessions: dict[str, int] = {}


def admin_user(request: Request, db: Session = Depends(get_db)) -> User:
    sid = request.cookies.get("arc_admin")
    uid = _sessions.get(sid or "")
    if not uid:
        raise HTTPException(status_code=401, detail="admin login required")
    u = db.get(User, uid)
    if not u or not u.is_admin:
        raise HTTPException(status_code=401, detail="not admin")
    return u


# ---------- pages ----------
@router.get("/", response_class=HTMLResponse)
def admin_page():
    with open(os.path.join("web", "admin.html"), encoding="utf-8") as f:
        return f.read()


@router.get("/login", response_class=HTMLResponse)
def login_page():
    with open(os.path.join("web", "login.html"), encoding="utf-8") as f:
        return f.read()


@router.post("/login")
def login(username: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.username == username).first()
    if not u or not u.is_admin or not verify_password(password, u.password_hash):
        raise HTTPException(status_code=401, detail="bad credentials")
    sid = secrets.token_urlsafe(24)
    _sessions[sid] = u.id
    resp = RedirectResponse("/admin/", status_code=302)
    resp.set_cookie("arc_admin_sid", sid)  # renamed below
    resp.set_cookie("arc_admin", sid)
    return resp


# ---------- management API ----------
@router.get("/api/overview")
def overview(db: Session = Depends(get_db), _: User = Depends(admin_user)):
    return {
        "users": db.query(User).count(),
        "scores": db.query(Score).count(),
        "content": db.query(ContentEntry).count(),
    }


@router.get("/api/users")
def list_users(q: str | None = None, db: Session = Depends(get_db), _: User = Depends(admin_user)):
    query = db.query(User)
    if q:
        query = query.filter(User.username.contains(q))
    return [
        {"id": u.id, "username": u.username, "name": u.name, "usercode": u.usercode,
         "ptt": u.ptt, "created_at": u.created_at.isoformat() if u.created_at else None}
        for u in query.order_by(User.id).limit(200)
    ]


@router.post("/api/users")
def create_user(username: str = Form(...), password: str = Form(...),
                is_admin: bool = Form(False), db: Session = Depends(get_db),
                _: User = Depends(admin_user)):
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(400, "user exists")
    u = User(username=username, password_hash=hash_password(password),
             usercode=f"{secrets.randbelow(10**9):09d}", is_admin=is_admin)
    db.add(u)
    db.commit()
    return {"id": u.id}


@router.delete("/api/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), _: User = Depends(admin_user)):
    u = db.get(User, user_id)
    if u:
        db.delete(u)
        db.commit()
    return {"ok": True}


@router.get("/api/leaderboard")
def leaderboard(db: Session = Depends(get_db), _: User = Depends(admin_user)):
    rows = db.query(User).order_by(User.ptt.desc()).limit(100).all()
    return [{"rank": i + 1, "username": u.username, "name": u.name, "ptt": u.ptt}
            for i, u in enumerate(rows)]


@router.get("/api/content")
def list_content(db: Session = Depends(get_db), _: User = Depends(admin_user)):
    return [{"id": c.id, "kind": c.kind, "entry_id": c.entry_id, "enabled": c.enabled,
             "updated_at": c.updated_at.isoformat() if c.updated_at else None}
            for c in db.query(ContentEntry).order_by(ContentEntry.id).all()]


@router.post("/api/content")
async def add_content(kind: str = Form(...), entry_id: str = Form(...),
                      payload: str = Form(...), db: Session = Depends(get_db),
                      _: User = Depends(admin_user)):
    try:
        json.loads(payload)
    except Exception:
        raise HTTPException(400, "payload must be valid JSON")
    row = db.query(ContentEntry).filter_by(kind=kind, entry_id=entry_id).first()
    if row:
        row.payload = payload
        row.enabled = True
    else:
        db.add(ContentEntry(kind=kind, entry_id=entry_id, payload=payload))
    db.commit()
    return {"ok": True}


@router.delete("/api/content/{content_id}")
def delete_content(content_id: int, db: Session = Depends(get_db), _: User = Depends(admin_user)):
    row = db.get(ContentEntry, content_id)
    if row:
        db.delete(row)
        db.commit()
    return {"ok": True}


@router.post("/api/songs/upload")
async def upload_song(song_id: str = Form(...), file: UploadFile = File(...),
                      _: User = Depends(admin_user)):
    """Upload one song asset (base.ogg / x.aff / yyy.jpg) into /data/songs/<song_id>/."""
    safe = song_id.replace("/", "_").replace("..", "_")
    dst_dir = os.path.join(settings.song_storage, safe)
    os.makedirs(dst_dir, exist_ok=True)
    fname = os.path.basename(file.filename or "file.bin").replace("/", "_")
    with open(os.path.join(dst_dir, fname), "wb") as f:
        while chunk := await file.read(1 << 20):
            f.write(chunk)
    return {"ok": True, "path": f"{safe}/{fname}"}


@router.post("/api/baseline/upload")
async def upload_baseline(name: str = Form(...), file: UploadFile = File(...),
                          _: User = Depends(admin_user)):
    """Upload a baseline catalogue file (songlist.json / packlist.json / unlocks.json / maps.json)
    into data/baseline/. These provide chart constants for PTT and the served catalogue."""
    safe = os.path.basename(name).replace("/", "_").replace("..", "_")
    if not safe.endswith(".json"):
        safe += ".json"
    dst_dir = os.path.join(settings.data_dir, "baseline")
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, safe)
    with open(dst, "wb") as f:
        while chunk := await file.read(1 << 20):
            f.write(chunk)
    import json as _json
    try:
        doc = _json.load(open(dst, encoding="utf-8"))
        info = {k: (len(v) if isinstance(v, list) else type(v).__name__) for k, v in doc.items()} \
            if isinstance(doc, dict) else {"type": type(doc).__name__}
    except Exception as e:
        info = {"parse_error": str(e)}
    return {"ok": True, "file": safe, "info": info}
