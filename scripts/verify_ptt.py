"""Verify legacy PTT = (best30 + recent10) / 40 via in-process DB."""
import os
import sys

os.environ["ARCAEA_DATA"] = r"F:\Arcaea crack\arcaea-server\data_local_test"
os.environ["ARCAEA_DB"] = "sqlite:///:memory:"
sys.path.insert(0, r"F:\Arcaea crack\arcaea-server")

from app.db import Base, engine, SessionLocal  # noqa: E402
from app.models import User, Score  # noqa: E402
from app.api import recompute_ptt  # noqa: E402
from app.ptt import compute_ptt_legacy  # noqa: E402

Base.metadata.create_all(engine)
db = SessionLocal()
u = User(id=9000001, username="ptttester", password_hash="x", email="x@x.com",
         name="ptttester", usercode="0000000001")
db.add(u)
db.commit()

# 40 plays: ratings 12.00 down to 8.05 (step 0.1)
import datetime
t0 = datetime.datetime(2026, 1, 1)
for i in range(40):
    db.add(Score(user_id=9000001, song_id=f"song{i}", rating_class=2,
                 score=9900000, rating=12.0 - i * 0.1,
                 clear_type=1, played_at=t0 + datetime.timedelta(minutes=i)))
db.commit()

ptt = recompute_ptt(db, u)
best30 = sorted((12.0 - i * 0.1 for i in range(40)), reverse=True)[:30]
recent10 = [12.0 - i * 0.1 for i in range(39, 29, -1)]  # last 10 by time (newest first)
expected = (sum(best30) + sum(recent10)) / 40
print(f"computed PTT: {ptt:.4f}  expected(legacy): {expected:.4f}")
assert abs(ptt - expected) < 1e-9, "legacy PTT mismatch"
print("PASS: (best30 + recent10) / 40 verified")
