"""Public smoke test for the Arcaea private server (through Cloudflare tunnel)."""
import hashlib
import json
import sys
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "https://arcaea.tipb5.top"
UA = "Mozilla/5.0 (Linux; Android 9) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"


def call(method, path, data=None, headers=None, auth=None):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    if auth:
        import base64
        h["Authorization"] = "Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
    req = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=30)
        return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def main():
    import random
    uname = f"tester{random.randint(1000, 9999)}"
    pw = "test1234"

    st, reg = call("POST", "/user", {"username": uname, "password": pw, "name": uname, "email": f"{uname}@t.com"})
    print(f"[1] register {uname}: HTTP {st}  user_id={reg.get('user_id') or reg.get('value', {}).get('user_id')}")
    assert st == 200, reg

    st, login = call("POST", "/auth/login", {"grant_type": "password"}, auth=(uname, pw))
    print(f"[2] login: HTTP {st}  token={str(login.get('access_token'))[:16]}...")
    assert st == 200 and login.get("access_token"), login
    tok = login["access_token"]
    B = {"Authorization": f"Bearer {tok}"}

    st, me = call("GET", "/user/me", headers=B)
    print(f"[3] user/me: HTTP {st}  name={me.get('value', me).get('name') if isinstance(me.get('value', me), dict) else '?'}")
    assert st == 200, me

    st, tk = call("GET", "/score/token", headers=B)
    val = tk.get("value", tk)
    print(f"[4] score/token: HTTP {st}  token={str(val.get('token'))[:12]}... stamina={val.get('stamina')}")
    assert st == 200, tk

    st, sv = call("POST", "/user/me/save", {
        "song_data": json.dumps({"": []}), "song_checksum": hashlib.md5(json.dumps({"": []}).encode()).hexdigest(),
    }, headers=B)
    print(f"[5] user/me/save: HTTP {st}  -> {str(sv)[:80]}")

    st, sl = call("GET", "/songs/songlist")
    songs = sl.get("songs") if isinstance(sl, dict) else None
    print(f"[6] songs/songlist: HTTP {st}  songs={len(songs) if songs is not None else '?'}")

    st, st2 = call("GET", "/health")
    print(f"[7] health: HTTP {st}  {st2}")

    admin = call("GET", "/admin/")
    print(f"[8] admin UI: HTTP {admin[0]}")
    print("SMOKE DONE")


if __name__ == "__main__":
    main()
