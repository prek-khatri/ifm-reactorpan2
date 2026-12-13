"""Shared helpers: .env, disk cache, geometry (from Stride, Telem removed)."""
import hashlib, json, math, os, time
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache"
CACHE.mkdir(exist_ok=True)


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

FRESH = set()   # cache kinds to re-fetch live this run (e.g. {"routes", "meteo"}); the response still overwrites the cache


def cached_post(kind, url, body, headers, timeout=120):
    key = hashlib.sha256((url + json.dumps(body, sort_keys=True) + headers.get("X-Goog-FieldMask", "")).encode()).hexdigest()[:24]
    f = CACHE / f"{kind}-{key}.json"
    if f.exists() and kind not in FRESH:
        return json.loads(f.read_text()), True
    for attempt in range(4):
        r = httpx.post(url, json=body, headers=headers, timeout=timeout)
        if r.status_code in (429, 503, 504) and attempt < 3:
            time.sleep(5 * (attempt + 1))
            continue
        break
    if r.status_code >= 400:
        raise RuntimeError(f"{kind} HTTP {r.status_code}: {r.text[:300]}")
    data = r.json()
    f.write_text(json.dumps(data))
    return data, False


def cached_get(kind, url, timeout=30):
    key = hashlib.sha256(url.encode()).hexdigest()[:24]
    f = CACHE / f"{kind}-{key}.json"
    if f.exists() and kind not in FRESH:
        return json.loads(f.read_text())
    r = httpx.get(url, timeout=timeout)
    r.raise_for_status()
    f.write_text(r.text)
    return r.json()


def haversine(lat1, lng1, lat2, lng2):
    p = math.pi / 180
    a = math.sin((lat2 - lat1) * p / 2) ** 2 + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lng2 - lng1) * p / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def decode_polyline(s):
    pts, i, lat, lng = [], 0, 0, 0
    while i < len(s):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += delta
            else:
                lng += delta
        pts.append((lat / 1e5, lng / 1e5))
    return pts
