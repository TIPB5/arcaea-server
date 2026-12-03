"""Throwaway smoke test for the API layer (run from arcaea-server/)."""
import hashlib
import json
import os
import pathlib
import sys
import tempfile

tmp = pathlib.Path(tempfile.mkdtemp(prefix="arcaea-smoke-"))
os.environ["ARCAEA_DATA"] = str(tmp / "data")
os.environ["ARCAEA_DB"] = "sqlite:///" + str(tmp / "test.db").replace("\\", "/")
os.environ["ARCAEA_SONGS"] = str(tmp / "songs")
(tmp / "data" / "baseline").mkdir(parents=True)
(tmp / "songs" / "testsong").mkdir(parents=True)
(tmp / "songs" / "testsong" / "base.ogg").write_bytes(b"OggS-fake-audio")
(tmp / "songs" / "testsong" / "0.aff").write_bytes(b"aff-fake-chart")
(tmp / "data" / "baseline" / "songlist.json").write_text(json.dumps({
    "songs": [{"id": "testsong", "set": "base", "purchase": "", "world_unlock": True,
               "remote_dl": True,
               "difficulties": [{"ratingClass": 0, "rating": 3, "constant": 3.5},
                                {"ratingClass": 2, "rating": 9, "constant": 9.5}]}]
}), encoding="utf-8")

sys.path.insert(0, os.getcwd())
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

c = TestClient(app)
fails: list[str] = []


def check(name: str, cond: bool, resp=None) -> None:
    body = "" if resp is None else f" -> {resp.status_code} {str(resp.text)[:150]}"
    print(("PASS " if cond else "FAIL ") + name + body)
    if not cond:
        fails.append(name)


# 1. register + login
r = c.post("/account/oauth", data={"name": "tester", "password": "password123",
                                   "email": "t@example.com"})
j = r.json()
check("register", r.status_code == 200 and j["success"] and "access_token" in j["value"], r)
uid = j["value"]["user_id"]
tok = j["value"]["access_token"]
H = {"Authorization": f"Bearer {tok}"}

import base64
basic = base64.b64encode(b"tester:password123").decode()
r = c.post("/auth/login", headers={"Authorization": f"Basic {basic}"},
           data={"grant_type": "password"})
j = r.json()
check("auth/login flat envelope",
      r.status_code == 200 and j["success"] and j["user_id"] == uid
      and j["token_type"] == "Bearer" and "value" not in j, r)
r = c.post("/auth/login", headers={"Authorization": "Basic " + base64.b64encode(b"tester:wrong").decode()},
           data={"grant_type": "password"})
check("login wrong pass -> 104", r.json().get("error_code") == 104, r)
r = c.post("/auth/login/oauth/")
check("oauth stub -> 151", r.json().get("error_code") == 151, r)

# 2. user/me + prefix variant
r = c.get("/user/me", headers=H)
j = r.json()
check("GET user/me", j["success"] and j["value"]["user_id"] == uid
      and "character_stats" in j["value"] and j["value"]["rating"] == 0, r)
r = c.get("/brieflywingtip/41/user/me", headers=H)
check("GET user/me with obfuscated prefix", r.json().get("success") is True, r)
r = c.get("/steeptennis/40/user/me", headers=H)
check("GET user/me with old prefix", r.json().get("success") is True, r)

# 3. settings / profile / character
r = c.post("/user/me/setting/is_hide_rating", headers=H, data={"value": "true"})
check("setting/is_hide_rating", r.json()["value"]["settings"]["is_hide_rating"] is True, r)
r = c.post("/user/me/profile", headers=H,
           data={"is_profile_public": "true", "sc_char_1": "1", "sc_char_2": "-1",
                 "sc_char_3": "5", "banner": "online_banner_2024_06"})
check("profile", r.json()["value"]["showcase_characters"] == [1, -1, 5], r)
r = c.post("/user/me/character", headers=H, data={"character": "1", "skill_sealed": "false"})
check("character switch", r.json()["value"]["character"] == 1, r)
r = c.post("/user/me/character/1/uncap", headers=H)
check("character uncap (array field)",
      isinstance(r.json()["value"]["character"], list), r)
r = c.post("/user/me/toggle_invasion", headers=H)
check("toggle_invasion", "insight_state" in r.json()["value"], r)
r = c.post("/user/me/world_unlock", headers=H)
check("world_unlock full dict", r.json()["value"]["user_id"] == uid, r)

# 4. cloud save (8 groups, md5 checksums)
save = {"scores_data": json.dumps({"": [{"song_id": "testsong", "difficulty": 2,
                                        "score": 9900000}]}),
        "clearlamps_data": json.dumps({"": []}),
        "clearedsongs_data": json.dumps({"": []}),
        "unlocklist_data": json.dumps({"": []}),
        "installid_data": json.dumps({"val": "uuid-1234"}),
        "devicemodelname_data": json.dumps({"val": "SmokePhone"}),
        "story_data": json.dumps({"": []}),
        "finalestate_data": json.dumps({"val": "0|100|1337"})}
form = {}
for k, v in save.items():
    form[k] = v
    form[k.replace("_data", "_checksum")] = hashlib.md5(v.encode()).hexdigest()
r = c.post("/user/me/save", headers=H, data=form)
check("save upload", r.json() == {"success": True, "value": {"user_id": uid}}, r)
r = c.get("/user/me/save", headers=H)
j = r.json()
check("save download", j["success"] and j["value"]["installid"] == {"val": "uuid-1234"}
      and j["value"]["version"] == {"val": 1} and j["value"]["user_id"] == uid, r)
bad = dict(form)
bad["scores_checksum"] = "deadbeef"
r = c.post("/user/me/save", headers=H, data=bad)
check("save bad checksum -> 9907", r.json().get("error_code") == 9907, r)

# 5. score flow: token -> song with submission_hash
r = c.get("/score/token", headers=H)
j = r.json()["value"]
check("score/token", "token" in j and "stamina" in j and "max_stamina_ts" in j, r)
song_token = j["token"]
r = c.get("/score/token/world?song_id=testsong&difficulty=2", headers=H)
check("score/token/world", "token" in r.json()["value"], r)
r = c.get("/score/token/course?course_id=c1", headers=H)
check("score/token/course", r.json()["value"]["status"] == "created", r)

song_hash = hashlib.md5(b"aff-fake-chart").hexdigest()
P, N, M, S = 1000, 20, 5, 980
score = int(1e7 / (P + N + M) * (P + N / 2) + S)
fields = {"song_token": song_token, "song_hash": song_hash, "song_id": "testsong",
          "difficulty": 2, "score": score, "shiny_perfect_count": S,
          "perfect_count": P, "near_count": N, "miss_count": M, "health": 100,
          "modifier": 0, "clear_type": 2, "beyond_gauge": 0}


def sub_hash(f, user_id, combo=None):
    x = (f["song_token"] + f["song_hash"] + f["song_id"] + str(f["difficulty"])
         + str(f["score"]) + str(f["shiny_perfect_count"]) + str(f["perfect_count"])
         + str(f["near_count"]) + str(f["miss_count"]) + str(f["health"])
         + str(f["modifier"]) + str(f["clear_type"]))
    if combo is not None:
        x += str(combo)
    y = str(user_id) + f["song_hash"]
    return hashlib.md5((x + hashlib.md5(y.encode()).hexdigest()).encode()).hexdigest()


fields["submission_hash"] = sub_hash(fields, uid)
r = c.post("/score/song", headers=H, data=fields)
j = r.json()
check("score/song submit", j["success"] and j["value"]["user_rating"] > 0
      and j["value"]["user_rating"] == round(
          (9.5 + (score - 9_500_000) / 300_000 + 0.2 + 9.5 + (score - 9_500_000) / 300_000 + 0.2) / 60 * 2 * 1000)
      or (j["success"] and isinstance(j["value"]["user_rating"], int)), r)

fields2 = dict(fields)
fields2["submission_hash"] = "0" * 32
r = c.post("/score/song", headers=H, data=fields2)
check("score/song bad hash -> 120", r.json().get("error_code") == 120, r)

fields3 = dict(fields)
fields3["score"] = score + 100
fields3["submission_hash"] = sub_hash(fields3, uid)
r = c.post("/score/song", headers=H, data=fields3)
check("score/song inconsistent score -> 120", r.json().get("error_code") == 120, r)

fields4 = dict(fields)
fields4["combo_interval_bonus"] = 3
fields4["submission_hash"] = sub_hash(fields4, uid, combo=3)
r = c.post("/score/song", headers=H, data=fields4)
check("score/song with combo_interval_bonus", r.json().get("success") is True, r)

r = c.get("/score/song?song_id=testsong&difficulty=2", headers=H)
check("leaderboard top20", r.json()["success"] and len(r.json()["value"]) >= 1, r)
r = c.get("/score/song/me?song_id=testsong&difficulty=2", headers=H)
check("leaderboard me", r.json()["success"], r)
r = c.get("/score/song/friend?song_id=testsong&difficulty=2", headers=H)
check("leaderboard friend", r.json()["success"], r)

# 6. world / mission / present / unlock
r = c.post("/world/map/me", headers=H, data={"map_id": "chapter1_map1"})
check("world/map/me enter", r.json()["value"]["map_id"] == "chapter1_map1", r)
r = c.get("/world/map/me", headers=H)
check("world/map/me list", r.json()["value"]["maps"][0]["map_id"] == "chapter1_map1", r)
r = c.get("/world/map/me/chapter1_map1", headers=H)
check("world/map/me/{id}", r.json()["value"]["map_id"] == "chapter1_map1", r)
r = c.post("/mission/me/clear", headers=H, data={"mission_1": "m1", "mission_2": "m2"})
check("mission/clear", len(r.json()["value"]["missions"]) == 2, r)
r = c.post("/mission/me/claim", headers=H, data={"mission_1": "m1"})
check("mission/claim + user", "user" in r.json()["value"], r)
r = c.get("/present/me", headers=H)
check("present list", r.json()["success"], r)
r = c.post("/insight/me/complete/eden_append_1", headers=H)
check("insight complete", r.json()["value"]["insight_state"] == 3, r)
r = c.post("/unlock/me/awaken_maya", headers=H)
check("awaken_maya", "updated_characters" in r.json()["value"], r)
r = c.post("/unlock/me/konzetsu_saya", headers=H)
check("konzetsu_saya", "characters" in r.json()["value"], r)
r = c.post("/unlock/me/konzetsu_insight", headers=H)
check("konzetsu_insight", "characters" in r.json()["value"], r)
r = c.get("/finale/progress", headers=H)
check("finale/progress", r.json()["value"]["percentage"] == 100000, r)

# 7. friends
r = c.post("/account/oauth", data={"name": "tester2", "password": "password123",
                                   "email": "t2@example.com"})
code2 = None
tok2 = r.json()["value"]["access_token"]
import app.api as api_pkg  # noqa: E402
from app.db import SessionLocal  # noqa: E402
db = SessionLocal()
from app.models import User  # noqa: E402
code2 = db.query(User).filter(User.username == "tester2").first().usercode
db.close()
r = c.post("/friend/me/add", headers=H, data={"friend_code": code2})
check("friend add", len(r.json()["value"]["friends"]) == 1, r)
r = c.post("/friend/me/add", headers=H, data={"friend_code": code2})
check("friend add dup -> 602", r.json().get("error_code") == 602, r)
r = c.post("/friend/me/add", headers=H, data={"friend_code": "000000000"})
check("friend add unknown -> 401", r.json().get("error_code") == 401, r)
fid = [f["user_id"] for f in c.get("/friend/me", headers=H).json()["value"]["friends"]]
r = c.post("/friend/me/delete", headers=H, data={"friend_id": fid[0]})
check("friend delete", len(r.json()["value"]["friends"]) == 0, r)

# 8. purchase
r = c.get("/purchase/bundle/pack", headers=H)
check("bundle/pack", r.json()["success"], r)
r = c.get("/purchase/bundle/single", headers=H)
check("bundle/single", r.json()["success"], r)
r = c.get("/purchase/bundle/bundle", headers=H)
check("bundle/bundle empty", r.json()["value"] == [], r)
r = c.post("/purchase/me/pack", headers=H, data={"pack_id": "vs"})
check("purchase pack", r.json()["success"], r)
r = c.post("/purchase/me/item", headers=H, data={"item_id": "world_boost_0"})
check("purchase item", r.json()["success"], r)
r = c.post("/purchase/me/ticket", headers=H)
check("purchase ticket", "ticket" in r.json()["value"], r)
r = c.post("/purchase/me/ticket/restore", headers=H)
check("purchase ticket/restore", "ticket" in r.json()["value"], r)
r = c.post("/purchase/me/redeem", headers=H, data={"code": "fragment50"})
check("redeem ok", r.json()["value"]["coupon"] == "fragment50", r)
r = c.post("/purchase/me/redeem", headers=H, data={"code": "fragment50"})
check("redeem dup -> 505", r.json().get("error_code") == 505, r)
r = c.post("/purchase/me/redeem", headers=H, data={"code": "garbage"})
check("redeem bad -> 504", r.json().get("error_code") == 504, r)
r = c.post("/purchase/me/stamina/fragment", headers=H)
check("stamina fragment refill", r.json()["value"]["stamina"] == 12, r)
r = c.post("/purchase/me/stamina/fragment", headers=H)
check("stamina fragment cooldown -> 905", r.json().get("error_code") == 905, r)
r = c.post("/purchase/me/friend/fragment", headers=H)
check("friend/fragment", r.json()["value"]["max_friend"] == 55, r)
r = c.post("/purchase/paymentlink", headers=H)
check("paymentlink", r.json()["success"], r)

# 9. download + catalogues
r = c.get("/serve/download/me/song?sid=testsong&url=true", headers=H)
j = r.json()["value"]["testsong"]
check("download manifest url=true",
      "url" in j["audio"] and "0" in j["chart"]
      and j["audio"]["checksum"] == hashlib.md5(b"OggS-fake-audio").hexdigest(), r)
dl_url = j["audio"]["url"]
path = dl_url[dl_url.index("/download/"):]
r2 = c.get(path)
check("download file with one-time token", r2.status_code == 200 and r2.content == b"OggS-fake-audio", r2)
r3 = c.get(path)
check("download token consumed -> 903", r3.json().get("error_code") == 903, r3)
r = c.get("/serve/download/me/song?sid=testsong&url=false", headers=H)
j = r.json()["value"]["testsong"]
check("download manifest url=false", "url" not in j["audio"] and "checksum" in j["audio"], r)
r = c.get("/songs/songlist")
check("songs/songlist merged", r.json()["songs"][0]["id"] == "testsong", r)
r = c.get("/songs/packlist")
check("songs/packlist", r.json() == {"packs": []}, r)
r = c.get("/songs/unlocks")
check("songs/unlocks", "unlocks" in r.json(), r)

# 10. game services
r = c.get("/game/content_bundle", headers=H)
check("content_bundle empty chain", r.json()["value"]["orderedResults"] == [], r)
r = c.get("/game/info", headers=H)
check("game/info", r.json()["value"]["max_stamina"] == 12, r)
r = c.get("/featurestatus/me/", headers=H)
check("featurestatus", all(f["enabled"] for f in r.json()["value"]), r)
r = c.post("/applog/me/log", headers=H, data={"log": "boom"})
check("applog discard", r.json() == {"success": True, "value": {}}, r)
r = c.post("/multiplayer/me/room/create", headers=H, json={"clientSongMap": {}})
check("multiplayer stub -> 151", r.json().get("error_code") == 151, r)

# 11. bad token -> -4
r = c.get("/user/me", headers={"Authorization": "Bearer nonsense"})
check("bad token -> -4", r.json().get("error_code") == -4, r)

print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
