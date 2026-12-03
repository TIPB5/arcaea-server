"""Final download verification: manifest -> token URL -> bytes -> md5 check."""
import hashlib
import json
import random
import urllib.parse
import urllib.request
import base64

BASE = "https://arcaea.tipb5.top"
UA = "Mozilla/5.0 (Linux; Android 9) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"


def call(method, path, data=None, headers=None, auth=None, raw=False):
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    if auth:
        h["Authorization"] = "Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
    req = urllib.request.Request(BASE + path, data=body, headers=h, method=method)
    try:
        r = urllib.request.urlopen(req, timeout=120)
        payload = r.read()
        return r.status, (payload if raw else json.loads(payload or b"{}"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}


def main():
    uname = f"dl{random.randint(1000, 9999)}"
    call("POST", "/user", {"username": uname, "password": "test1234", "name": uname, "email": f"{uname}@t.com"})
    _, login = call("POST", "/auth/login", {"grant_type": "password"}, auth=(uname, "test1234"))
    B = {"Authorization": f"Bearer {login['access_token']}"}

    st, man = call("GET", "/serve/download/me/song?sid=testupload&url=true", headers=B)
    val = man.get("value", man)
    audio = val["testupload"]["audio"]
    print(f"[1] manifest: HTTP {st}  checksum={audio['checksum']}  url={audio['url']}")

    url = audio["url"].replace("http://localhost:8080", BASE)
    st, data = call("GET", urllib.parse.urlparse(url).path + "?" + urllib.parse.urlparse(url).query,
                    headers=B, raw=True)
    md5 = hashlib.md5(data).hexdigest() if isinstance(data, bytes) else "?"
    print(f"[2] download: HTTP {st}  size={len(data)}  md5={md5}")
    ok = st == 200 and md5 == audio["checksum"] == "a6d76cd9a732e2ad7d9b146603d33dd1"
    print("[3] checksum match:", "PASS" if ok else "FAIL")

    # second fetch of same token should be consumed -> 903/403
    st2, body2 = call("GET", urllib.parse.urlparse(url).path + "?" + urllib.parse.urlparse(url).query,
                      headers=B, raw=True)
    print(f"[4] token one-time check: second fetch HTTP {st2} (expect 903/403)")
    print("DOWNLOAD FLOW", "PASSED" if ok else "FAILED")


if __name__ == "__main__":
    main()
