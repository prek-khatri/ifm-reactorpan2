"""A real photo of the key spot, to start the PAN 2 clip from.

Order: Google Places photo of the named stop (Places API (New) Text Search + Place Photos),
then Street View Static at the coordinates. None if neither exists: then we show facts only, no video.
Every photo keeps its source and author attribution for the glass box."""
import hashlib, json, os
import httpx
from .core import CACHE, cached_post

PHOTOS = CACHE / "photos"
PHOTOS.mkdir(exist_ok=True)
MAX_PAID = 40           # photo lookups per run (cached repeats are free); lighting needs 2 views per step
CALLS = {"paid": 0}


def _key():
    return os.environ["GOOGLE_MAPS_API_KEY"]


def _get(url, params, out):
    if out.exists():
        return True
    if CALLS["paid"] >= MAX_PAID:
        raise RuntimeError(f"Photo cap reached ({MAX_PAID} lookups this run)")
    CALLS["paid"] += 1
    r = httpx.get(url, params={**params, "key": _key()}, timeout=60, follow_redirects=True)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
        return False
    out.write_bytes(r.content)
    return True


def place_photo(query, lat, lng, pick=0, max_m=120):
    """Photo of a named place near lat/lng (e.g. a station). Returns dict or None."""
    body = {"textQuery": query, "maxResultCount": 1,
            "locationBias": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": 300}}}
    data, _ = cached_post("textsearch", "https://places.googleapis.com/v1/places:searchText", body,
                          {"X-Goog-Api-Key": _key(), "X-Goog-FieldMask": "places.id,places.displayName,places.photos,places.location"})
    places = data.get("places") or []
    if not places or not places[0].get("photos"):
        return None
    p = places[0]
    from .core import haversine
    loc = p.get("location") or {}
    if loc and haversine(lat, lng, loc["latitude"], loc["longitude"]) > max_m:
        return None   # Google matched a place too far from the stop: not a photo of this spot
    ph = p["photos"][min(pick, len(p["photos"]) - 1)]
    out = PHOTOS / (hashlib.sha256(ph["name"].encode()).hexdigest()[:20] + ".jpg")
    if not _get(f"https://places.googleapis.com/v1/{ph['name']}/media", {"maxWidthPx": 1248}, out):
        return None
    authors = [a.get("displayName") for a in ph.get("authorAttributions", [])]
    return {"path": str(out), "source": f"Google Maps photo of {p['displayName']['text']}",
            "author": ", ".join(a for a in authors if a) or "unknown", "kind": "real photo"}


def street_view(lat, lng, heading=None):
    """Street View Static at a point (needs Street View Static API enabled). Returns dict or None."""
    out = PHOTOS / (hashlib.sha256(json.dumps([round(lat, 5), round(lng, 5), heading]).encode()).hexdigest()[:20] + ".jpg")
    saved = out.with_suffix(".json")
    if saved.exists() and out.exists():          # found before: reuse, don't depend on another live lookup
        meta = json.loads(saved.read_text())
    else:
        meta = {}
        for _ in range(3):                       # the metadata lookup is free but occasionally refused; retry
            meta = httpx.get("https://maps.googleapis.com/maps/api/streetview/metadata",
                             params={"location": f"{lat},{lng}", "key": _key()}, timeout=30).json()
            if meta.get("status") in ("OK", "ZERO_RESULTS"):
                break
        if meta.get("status") != "OK":
            return None
        saved.write_text(json.dumps({k: meta.get(k) for k in ("date", "copyright", "pano_id", "location")}))
    params = {"size": "640x360", "location": f"{lat},{lng}", "fov": 90}
    if heading is not None:
        params["heading"] = heading
    if not _get("https://maps.googleapis.com/maps/api/streetview", params, out):
        return None
    return {"path": str(out), "source": f"Google Street View, {meta.get('date', 'date unknown')}",
            "author": meta.get("copyright", "Google"), "kind": "real photo"}
