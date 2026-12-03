"""Upload baseline catalogue files + a test song through the public tunnel (multipart)."""
import json
import mimetypes
import os
import sys
import urllib.request
import uuid

BASE = "https://arcaea.tipb5.top"
UA = "Mozilla/5.0 (Linux; Android 9) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36"
SONGS = r"F:\Arcaea crack\apk_extracted\assets\songs"


def multipart(fields: dict, files: list[tuple[str, str, bytes]]):
    boundary = uuid.uuid4().hex
    body = b""
    for k, v in fields.items():
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
    for name, fname, data in files:
        ct = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{fname}\"\r\n"
                 f"Content-Type: {ct}\r\n\r\n").encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def post(path, fields, files, token=None):
    body, ct = multipart(fields, files)
    h = {"User-Agent": UA, "Content-Type": ct}
    if token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=body, headers=h, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=120)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def form_post(path, fields, token=None):
    import urllib.parse
    body = urllib.parse.urlencode(fields).encode()
    h = {"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, data=body, headers=h, method="POST")
    try:
        r = urllib.request.urlopen(req, timeout=60)
        return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def admin_login():
    import base64
    h = {"User-Agent": UA}
    req = urllib.request.Request(BASE + "/admin/login", method="GET", headers=h)
    # form login to get session cookie
    data = urllib.parse.urlencode({"username": "admin", "password": "arcaea-admin"}).encode()
    h2 = {"User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"}
    req = urllib.request.Request(BASE + "/admin/login", data=data, headers=h2, method="POST")
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
    jar = None
    for h in opener.handlers:
        if isinstance(h, urllib.request.HTTPCookieProcessor):
            jar = h.cookiejar
    try:
        r = opener.open(req, timeout=30)
        cookies = "; ".join(f"{c.name}={c.value}" for c in jar)
        return cookies
    except urllib.error.HTTPError as e:
        print("admin login fail:", e.code, e.read()[:200])
        return ""


import urllib.parse  # noqa

def main():
    cookies = admin_login()
    print("[admin] cookies:", cookies[:60])
    h = {"Cookie": cookies}

    # 1) baseline uploads
    for name in ("songlist", "packlist", "unlocks"):
        src = os.path.join(SONGS, name)
        data = open(src, "rb").read()
        body, ct = multipart({"name": f"{name}.json"}, [("file", f"{name}.json", data)])
        req = urllib.request.Request(BASE + "/admin/api/baseline/upload", data=body,
                                     headers={"User-Agent": UA, "Content-Type": ct, "Cookie": cookies},
                                     method="POST")
        try:
            r = urllib.request.urlopen(req, timeout=120)
            print(f"[baseline] {name}.json {len(data)}B ->", r.read().decode()[:120])
        except urllib.error.HTTPError as e:
            print(f"[baseline] {name} FAIL {e.code}:", e.read().decode()[:200])

    # 2) verify served songlist
    req = urllib.request.Request(BASE + "/songs/songlist", headers={"User-Agent": UA})
    doc = json.load(urllib.request.urlopen(req, timeout=30))
    print("[verify] served songs:", len(doc.get("songs", [])))

    # 3) upload a test song (base.ogg + 0.aff from a base song) and test download manifest
    song_id = "testupload"
    for fname, fpath in [("base.ogg", os.path.join(SONGS, "worldexecuteme", "base.ogg")),
                         ("0.aff", os.path.join(SONGS, "worldexecuteme", "0.aff"))]:
        data = open(fpath, "rb").read()
        body, ct = multipart({"song_id": song_id}, [("file", fname, data)])
        req = urllib.request.Request(BASE + "/admin/api/songs/upload", data=body,
                                     headers={"User-Agent": UA, "Content-Type": ct, "Cookie": cookies},
                                     method="POST")
        try:
            r = urllib.request.urlopen(req, timeout=120)
            print(f"[song-upload] {fname} {len(data)}B ->", r.read().decode()[:100])
        except urllib.error.HTTPError as e:
            print(f"[song-upload] {fname} FAIL {e.code}:", e.read().decode()[:200])

    print("UPLOAD TEST DONE")


if __name__ == "__main__":
    main()
