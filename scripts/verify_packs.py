"""Local verification of the all-packs-unlocked change: boot the server on a scratch
data dir, register a user, assert user/me reports every catalog pack as owned."""
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

ROOT = r"F:\Arcaea crack\arcaea-server"
os.environ["ARCAEA_DATA"] = os.path.join(ROOT, "data_local_test")
os.environ["ARCAEA_DB"] = "sqlite:///" + os.path.join(ROOT, "data_local_test", "arcaea.db").replace("\\", "/")
os.makedirs(os.environ["ARCAEA_DATA"], exist_ok=True)
# fresh DB each run (keep baseline)
for _f in ("arcaea.db", "arcaea.db-journal", "arcaea.db-wal", "arcaea.db-shm"):
    _p = os.path.join(os.environ["ARCAEA_DATA"], _f)
    if os.path.exists(_p):
        os.remove(_p)
# seed baseline from the original game assets
_b = os.path.join(os.environ["ARCAEA_DATA"], "baseline")
os.makedirs(_b, exist_ok=True)
if not os.path.exists(os.path.join(_b, "packlist.json")):
    _src = json.load(open(r"F:\Arcaea crack\apk_extracted\assets\songs\packlist", encoding="utf-8"))
    _packs = _src.get("packs", _src) if isinstance(_src, dict) else _src
    json.dump({"packs": _packs}, open(os.path.join(_b, "packlist.json"), "w", encoding="utf-8"))
    print("seeded baseline:", len(_packs), "packs")

srv = subprocess.Popen(
    [os.path.join(ROOT, ".venv", "Scripts", "python.exe"), "-m", "uvicorn",
     "app.main:app", "--port", "8765"],
    cwd=ROOT, env={**os.environ})
try:
    for _ in range(30):
        try:
            urllib.request.urlopen("http://127.0.0.1:8765/health", timeout=2)
            break
        except Exception:
            time.sleep(1)
    UA = {"User-Agent": "local-test"}
    d = urllib.parse.urlencode(
        {"name": "packtest1", "password": "test1234", "email": "p@t.com"}).encode()
    req = urllib.request.Request("http://127.0.0.1:8765/user", data=d,
                                 headers={**UA, "Content-Type": "application/x-www-form-urlencoded"},
                                 method="POST")
    reg = json.load(urllib.request.urlopen(req, timeout=20))
    tok = reg["value"]["access_token"]
    ah = {**UA, "Authorization": "Bearer " + tok}

    me = json.load(urllib.request.urlopen(
        urllib.request.Request("http://127.0.0.1:8765/user/me", headers=ah), timeout=20))
    packs = me["value"].get("packs", [])
    cat = json.load(urllib.request.urlopen(
        urllib.request.Request("http://127.0.0.1:8765/purchase/bundle/pack", headers=ah), timeout=20))
    npacks = len(cat["value"])
    print(f"catalog packs: {npacks}, user/me packs owned: {len(packs)}")
    missing = [p.get('items', [{}])[0].get('id') for p in cat['value']] if packs != 'all' else []
    missing = [m for m in missing if m and m not in packs]
    print("missing:", missing if missing else "NONE - ALL PACKS OWNED")
    assert len(packs) >= npacks or not missing, "some catalog packs not owned!"
    print("PASS: all-packs-unlocked verified locally")
finally:
    srv.terminate()
    srv.wait(timeout=10)
