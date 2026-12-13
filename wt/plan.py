"""Google's routes, scored by minutes stuck outside, with options at the worst wait."""
import math
from datetime import timedelta
from .routes import fetch_routes, build_itinerary, sample_points
from .places import places_along, nearby, open_at, closes_after
from .core import haversine

RADIUS = 100      # an open place within ~1 minute's walk covers you
WALK_M_PER_MIN = 80


def stuck_outside(points, places):
    """Minutes walking or waiting with no open place within RADIUS, at the minute you're there."""
    stuck, per_point = 0.0, []
    for p in points:
        cover = sorted((round(haversine(p["lat"], p["lng"], pl["lat"], pl["lng"])), pl["name"])
                       for pl in places if haversine(p["lat"], p["lng"], pl["lat"], pl["lng"]) <= RADIUS
                       and open_at(pl, p["t"]))
        per_point.append(cover)
        if not cover:
            stuck += p["secs"]
    return round(stuck / 60, 1), per_point


SAME_START_MIN = 10   # our pick must leave within 10 min of Google's (fair comparison, as in Stride)

# Stride's search: Google's default answer first, then each transit mode on its own (surfaces routes the default hides)
SEARCHES = [(None, "Google default"), ({"allowedTravelModes": ["BUS"]}, "bus-only search"),
            ({"allowedTravelModes": ["TRAIN"]}, "train-only search"), ({"allowedTravelModes": ["RAIL"]}, "rail-only search")]


def plan(origin, destination, depart, mode="transit"):
    itins, seen = [], set()
    searches = [(None, "Google walking")] if mode == "walk" else SEARCHES
    for prefs, source in searches:
        for r in fetch_routes(origin, destination, depart, prefs, "WALK" if mode == "walk" else "TRANSIT"):
            itin = build_itinerary(r, depart)
            sig = (itin["leave"], itin["arrive"], tuple(s.get("line") for s in itin["segments"]))
            if sig not in seen:
                seen.add(sig)
                itin["source"] = source
                itins.append(itin)
    out, searches = [], 0
    for i, itin in enumerate(itins):
        pts = sample_points(itin)
        places, n = places_along(pts)
        searches += n
        stuck, cover = stuck_outside(pts, places)
        out.append({"index": i, "label": "Google's pick" if i == 0 else f"Alternative {i}", "source": itin["source"],
                    "itin": itin, "points": pts, "places": places, "stuck": stuck, "cover": cover})
    return out, searches


def pick(routes):
    """Stride's rule: among routes leaving within SAME_START_MIN of Google's, the one with strictly fewer
    (whole) minutes stuck outside; ties go to the earlier arrival. None if Google's is already the best."""
    google = routes[0]
    g_leave = google["itin"]["leave"]
    better = [r for r in routes[1:] if abs((r["itin"]["leave"] - g_leave).total_seconds()) <= SAME_START_MIN * 60
              and round(r["stuck"]) < round(google["stuck"])]
    if not better:
        return None
    best = min(better, key=lambda r: (r["stuck"], r["itin"]["arrive"]))
    best["label"] = "Stopwise pick"
    return best


def position_at(route, when):
    """The sampled point the user is at (closest in time) at a given minute."""
    return min(route["points"], key=lambda p: abs((p["t"] - when).total_seconds())) if route["points"] else None


def where_at(route, when):
    """What this route has you doing at a given minute: the segment covering it."""
    for s in route["itin"]["segments"]:
        if s["start"] <= when < s["end"]:
            return s
    return None


def key_moment(route):
    """The longest unbroken stretch stuck outside (consecutive uncovered points of one segment)."""
    best, run = None, []
    for p, c in zip(route["points"] + [None], route["cover"] + [[1]]):
        if p is not None and not c and (not run or (run[-1]["kind"] == p["kind"] and run[-1]["where"] == p["where"])):
            run.append(p)
            continue
        if run:
            mins = sum(x["secs"] for x in run) / 60
            if best is None or mins > best["minutes"]:
                best = {"start": run[0]["t"], "end": run[-1]["t"] + timedelta(seconds=run[-1]["secs"]),
                        "minutes": round(mins, 1), "kind": run[0]["kind"], "where": run[0]["where"],
                        "lat": run[len(run) // 2]["lat"], "lng": run[len(run) // 2]["lng"]}
        run = [p] if p is not None and not c else []
    return best


def worst_wait(route):
    """The wait segment with the most uncovered minutes."""
    best = None
    for seg in route["itin"]["segments"]:
        if seg["kind"] != "wait":
            continue
        mins = (seg["end"] - seg["start"]).total_seconds() / 60
        unc = sum(p["secs"] / 60 for p, c in zip(route["points"], route["cover"])
                  if p["kind"] == "wait" and p["where"] == seg["stop"] and not c)
        if unc > 0 and (best is None or unc > best[1]):
            best = (seg, unc, mins)
    return best


def options_at(seg, wait_min):
    """Option A: wait at the stop. Option B: wait inside the nearest place open for the whole wait."""
    a = {"name": "A", "title": f"Wait at {seg['stop']}", "outside_min": round(wait_min),
         "detail": f"Stand at the stop from {seg['start']:%-I:%M} until the {seg['end']:%-I:%M %p} departure."}
    cands = []
    for pl in nearby(seg["lat"], seg["lng"], radius=250):
        left = closes_after(pl, seg["start"])
        if left is None or left < wait_min + 5:
            continue
        d = haversine(seg["lat"], seg["lng"], pl["lat"], pl["lng"])
        cands.append((d, pl, left))
    if not cands:
        return a, None
    d, pl, left = min(cands, key=lambda x: x[0])
    walk = max(1, math.ceil(d / WALK_M_PER_MIN))
    if wait_min - 2 * walk < 3:
        return a, {"name": "B", "skipped": True, "title": f"Wait inside {pl['name']}",
                   "detail": f"Not worth it: {round(d)} m away, so you'd save under 3 minutes outside."}
    back = seg["end"] - timedelta(minutes=walk + 1)
    b = {"name": "B", "title": f"Wait inside {pl['name']}", "place": pl["name"], "type": pl["type"],
         "meters": round(d), "walk_min": walk, "outside_min": 2 * walk,
         "closes_in_min": left, "leave_place_at": back.strftime("%-I:%M %p"),
         "detail": f"Walk {walk} min to {pl['name']} ({round(d)} m), wait inside, walk back at {back:%-I:%M %p}."}
    return a, b


def stretches(route, min_minutes=1.0):
    """Every unbroken stretch stuck outside (walking or waiting with nothing open within RADIUS), in order.
    Each has where you are, from when to when, and the path points (for a street photo facing your direction)."""
    out, run = [], []

    def close():
        if not run:
            return
        m = sum(x["secs"] for x in run) / 60
        if m >= min_minutes:
            mid = run[len(run) // 2]
            out.append({"kind": run[0]["kind"], "where": run[0]["where"], "start": run[0]["t"],
                        "end": run[-1]["t"] + timedelta(seconds=run[-1]["secs"]), "minutes": round(m, 1),
                        "lat": mid["lat"], "lng": mid["lng"], "path": [(x["lat"], x["lng"]) for x in run]})
    for p, c in zip(route["points"], route["cover"]):
        gap = run and (p["t"] - (run[-1]["t"] + timedelta(seconds=run[-1]["secs"]))).total_seconds() > 60
        if not c and not gap and (not run or (run[-1]["kind"] == p["kind"] and run[-1]["where"] == p["where"])):
            run.append(p)
        else:
            close()
            run = [p] if not c else []
    close()
    return out


def bearing(a, b):
    """Compass heading from point a to point b (for Street View: face the way you walk)."""
    import math
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    return round((math.degrees(math.atan2(y, x)) + 360) % 360)
