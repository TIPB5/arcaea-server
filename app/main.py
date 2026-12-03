"""Arcaea private server — FastAPI entry."""
from fastapi import FastAPI
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .db import init_db
from .config import settings

app = FastAPI(title="Arcaea Server", version="1.0.0")

init_db()


def _bootstrap_admin():
    """Create the admin account from env config if it does not exist yet."""
    from .db import SessionLocal
    from .models import User
    from .auth import hash_password, make_usercode
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.username == settings.admin_user).first():
            db.add(User(username=settings.admin_user,
                        password_hash=hash_password(settings.admin_password),
                        name="Admin", usercode=make_usercode(db), is_admin=True))
            db.commit()
    finally:
        db.close()


_bootstrap_admin()

# ----- game API (filled from protocol spec) -----
from .api import auth as api_auth       # noqa: E402
from .api import user as api_user       # noqa: E402
from .api import score as api_score     # noqa: E402
from .api import world as api_world     # noqa: E402
from .api import friend as api_friend   # noqa: E402
from .api import purchase as api_purchase  # noqa: E402
from .api import serve as api_serve     # noqa: E402
from .api import game as api_game       # noqa: E402

for r in (api_auth.router, api_user.router, api_score.router, api_world.router,
          api_friend.router, api_purchase.router, api_serve.router, api_game.router):
    app.include_router(r)

# ----- admin web UI -----
from .admin import router as admin_router  # noqa: E402
app.include_router(admin_router)

app.mount("/static", StaticFiles(directory="web/static"), name="static")


@app.get("/")
def index():
    return RedirectResponse("/admin/")


@app.get("/health")
def health():
    return JSONResponse({"ok": True, "version": settings.app_version})
