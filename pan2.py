"""Minimal FastPAN2 client (stdlib only).

Usage:
  python3 pan2.py <image> "<prompt>" [seconds] [out_folder]
"""
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://api.reactor.inc"
MODEL = "reactor/fast-pan2"


def load_env():
    env = Path(__file__).with_name(".env")
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
    key = os.environ.get("REACTOR_API_KEY", "")
    if not key.startswith("rk_"):
        sys.exit("REACTOR_API_KEY missing or not rk_... — check .env")
    return key


def call(method, url, key=None, body=None, data=None, headers=None):
    h = dict(headers or {})
    if key:
        h["Authorization"] = f"Bearer {key}"
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read()
            return r.status, dict(r.headers), raw
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def upload(key, path):
    path = Path(path)
    data = path.read_bytes()
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    st, _, raw = call("POST", f"{BASE}/files", key,
                      body={"name": path.name, "size": len(data), "mime_type": mime})
    if st != 201:
        sys.exit(f"create file failed {st}: {raw[:400]!r}")
    f = json.loads(raw)
    st, _, raw = call("PUT", f["presigned_url"], data=data, headers={"Content-Type": mime})
    if st not in (200, 201, 204):
        sys.exit(f"upload PUT failed {st}: {raw[:400]!r}")
    return f["file_id"]


def generate(key, prompt, seconds=5, starting_frame=None, seed=1000):
    inp = {"prompt": prompt, "seconds": seconds, "seed": seed}
    if starting_frame:
        inp["starting_frame"] = starting_frame
    for wait in (0, 15, 30, 45):          # PAN 2 allows only a few new sessions at once: wait and retry on 429
        time.sleep(wait)
        st, _, raw = call("POST", f"{BASE}/generations", key, body={"model": MODEL, "input": inp})
        if st != 429:
            break
    if st != 202:
        sys.exit(f"generation create failed {st}: {raw[:400]!r}")
    gid = json.loads(raw)["id"]
    print("generation id:", gid)
    t0 = time.time()
    while True:
        st, hdr, raw = call("GET", f"{BASE}/generations/{gid}", key)
        if st in (429, 503):
            time.sleep(5)
            continue
        g = json.loads(raw)
        print(f"  {time.time() - t0:5.0f}s  {g['status']}")
        if g["status"] == "succeeded":
            return g, time.time() - t0
        if g["status"] == "failed":
            sys.exit(f"generation failed: {g.get('error')}")
        wait = hdr.get("Retry-After") or hdr.get("retry-after") or 5
        time.sleep(max(3, min(10, float(wait))))


def download(g, folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for f in g["files"]:
        st, _, raw = call("GET", f["url"])
        (folder / f["name"]).write_bytes(raw)
    return folder


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    key = load_env()
    img, prompt = sys.argv[1], sys.argv[2]
    seconds = int(sys.argv[3]) if len(sys.argv) > 3 else 5
    out = sys.argv[4] if len(sys.argv) > 4 else "out/test"
    fid = upload(key, img)
    print("uploaded:", fid)
    g, took = generate(key, prompt, seconds, fid)
    folder = download(g, out)
    print(f"done in {took:.0f}s -> {folder}/output.mp4")
    rj = folder / "result.json"
    if rj.exists():
        print(rj.read_text()[:1500])
