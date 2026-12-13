"""Open places near the route, from Google Places API (New), and open-at-minute checks.

Google's regularOpeningHours.periods use day 0 = Sunday. We turn them into minutes of the week
(0 = Sunday 00:00) so a check is one comparison, including past-midnight closes."""
import os
from .core import cached_post, haversine

URL = "https://places.googleapis.com/v1/places:searchNearby"
MASK = ",".join(["places.id", "places.displayName", "places.location", "places.primaryType",
                 "places.regularOpeningHours.periods", "places.businessStatus", "places.formattedAddress"])
TYPES = ["cafe", "restaurant", "convenience_store", "pharmacy", "library", "supermarket",
         "gas_station", "bar", "fast_food_restaurant", "bakery"]
WEEK = 7 * 24 * 60
# Places that match our types (often as a side type) but aren't somewhere you can just walk into at night.
NOT_WALK_IN = {"event_venue", "wedding_venue", "banquet_hall", "convention_center", "auditorium", "stadium", "arena"}


MAX_CALLS = 30          # hard cap on paid Places searches per run (cached repeats are free)
CALLS = {"paid": 0, "cached": 0}


def nearby(lat, lng, radius=150):
    lat, lng = round(lat, 4), round(lng, 4)   # ~10 m: nearby repeats hit the cache
    body = {"includedTypes": TYPES, "maxResultCount": 20,
            "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lng}, "radius": radius}}}
    from .core import CACHE
    import hashlib, json
    hdr = {"X-Goog-Api-Key": os.environ["GOOGLE_MAPS_API_KEY"], "X-Goog-FieldMask": MASK}
    key = hashlib.sha256((URL + json.dumps(body, sort_keys=True) + MASK).encode()).hexdigest()[:24]
    if not (CACHE / f"places-{key}.json").exists():
        if CALLS["paid"] >= MAX_CALLS:
            raise RuntimeError(f"Places cap reached ({MAX_CALLS} searches this run)")
        CALLS["paid"] += 1
    else:
        CALLS["cached"] += 1
    data, _ = cached_post("places", URL, body, hdr)
    out = []
    for p in data.get("places", []):
        if p.get("businessStatus", "OPERATIONAL") != "OPERATIONAL":
            continue
        if p.get("primaryType") in NOT_WALK_IN:
            continue  # e.g. One Yerba Buena: an event venue Google lists as "open 24 hours", but you can't step into it
        periods = (p.get("regularOpeningHours") or {}).get("periods")
        if not periods:
            continue  # no hours = we can't say it's open, so it never counts
        out.append({"key": p["id"], "name": p["displayName"]["text"], "type": p.get("primaryType"),
                    "lat": p["location"]["latitude"], "lng": p["location"]["longitude"],
                    "address": p.get("formattedAddress"), "ranges": _ranges(periods)})
    return out


def _wk(pt):
    return pt["day"] * 1440 + pt.get("hour", 0) * 60 + pt.get("minute", 0)


def _ranges(periods):
    # a single period with no close = open 24/7
    if len(periods) == 1 and "close" not in periods[0]:
        return [(0, WEEK)]
    out = []
    for p in periods:
        o = _wk(p["open"])
        c = _wk(p["close"]) if "close" in p else o + 1440
        if c <= o:
            c += WEEK  # wraps Saturday -> Sunday
        out.append((o, c))
    return out


def week_minute(when):
    # Python weekday(): Monday=0 ... Sunday=6 -> Google day: Sunday=0
    return ((when.weekday() + 1) % 7) * 1440 + when.hour * 60 + when.minute


def open_at(place, when):
    m = week_minute(when)
    return any(o <= m < c or o <= m + WEEK < c for o, c in place["ranges"])


def closes_after(place, when):
    """Minutes from `when` until this place closes (None if not open)."""
    m = week_minute(when)
    for o, c in place["ranges"]:
        for mm in (m, m + WEEK):
            if o <= mm < c:
                return c - mm
    return None


def places_along(points, spacing=200):
    """Search around every wait point and every ~spacing metres of walking. Deduped."""
    centers = []
    for p in points:
        if all(haversine(p["lat"], p["lng"], c[0], c[1]) > spacing for c in centers):
            centers.append((p["lat"], p["lng"]))
    found = {}
    for lat, lng in centers:
        for pl in nearby(lat, lng):
            found.setdefault(pl["key"], pl)
    return list(found.values()), len(centers)
