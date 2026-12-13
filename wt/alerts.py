"""Short alerts from real data only (never from the video), and a re-check that diffs a fresh fetch.

Alerts:  places you rely on that close soon after you get there; rain starting during the trip;
         the trip running after sunset.
Re-check: fetch Google Routes again (live, no cache), find the same lines, report changed times."""
from datetime import timedelta
from .core import cached_get, FRESH
from .places import closes_after
from .routes import fetch_routes, build_itinerary

CLOSE_SOON_MIN = 20


def _lines(itin):
    return tuple(s.get("line") for s in itin["segments"] if s["kind"] == "ride")


def alerts(route, f, lat, lng):
    out = []
    it = route["itin"]
    # places that cover you, closing within CLOSE_SOON_MIN of the minute you pass
    seen = set()
    for p, cover in zip(route["points"], route["cover"]):
        for _, name in cover[:1]:
            if name in seen:
                continue
            seen.add(name)
            pl = next(x for x in route["places"] if x["name"] == name)
            left = closes_after(pl, p["t"])
            if left is not None and left <= CLOSE_SOON_MIN:
                out.append({"kind": "closing", "text": f"{name} closes {left} min after you get there "
                            f"({(p['t'] + timedelta(minutes=left)):%-I:%M %p})", "source": "Google Places hours"})
    # rain during the trip window
    day, end = it["leave"].strftime("%Y-%m-%d"), it["arrive"].strftime("%Y-%m-%d")   # a trip can run past midnight
    w = cached_get("meteo", f"https://api.open-meteo.com/v1/forecast?latitude={lat:.3f}&longitude={lng:.3f}"
                   f"&hourly=temperature_2m,precipitation_probability,precipitation,weather_code,is_day"
                   f"&daily=sunset,sunrise&timezone=America/Los_Angeles&start_date={day}&end_date={end}")
    h = w["hourly"]
    hour = it["leave"].replace(minute=0, second=0, microsecond=0)
    while hour <= it["arrive"]:
        stamp = hour.strftime("%Y-%m-%dT%H:00")
        if stamp not in h["time"]:
            break
        i = h["time"].index(stamp)
        if h["precipitation"][i] >= 0.1 or h["precipitation_probability"][i] >= 50:
            out.append({"kind": "rain", "text": f"Rain likely from {hour:%-I %p} ({h['precipitation_probability'][i]}%)",
                        "source": "Open-Meteo"})
            break
        hour += timedelta(hours=1)
    if f["dark"]:
        out.append({"kind": "dark", "text": f"Dark the whole trip (sunset {f['sunset']})", "source": "Open-Meteo"})
    return out


def recheck(origin, destination, depart, route):
    """Fetch routes again live and compare the chosen route's lines and times."""
    FRESH.add("routes")
    try:
        fresh = []
        from .plan import SEARCHES
        for prefs, _ in SEARCHES:
            fresh += [build_itinerary(r, depart) for r in fetch_routes(origin, destination, depart, prefs)]
    finally:
        FRESH.discard("routes")
    old = route["itin"]
    same = [it for it in fresh if _lines(it) == _lines(old)]
    if not same:
        return [{"kind": "route", "text": f"{' → '.join(_lines(old))} no longer offered at this time: re-plan",
                 "source": "Google Routes (live)"}]
    new = min(same, key=lambda it: abs((it["leave"] - old["leave"]).total_seconds()))
    changes = []
    for a, b in zip([s for s in old["segments"] if s["kind"] == "ride"], [s for s in new["segments"] if s["kind"] == "ride"]):
        if a["start"] != b["start"]:
            d = round((b["start"] - a["start"]).total_seconds() / 60)
            changes.append({"kind": "time", "text": f"{a['line']} from {a['from']} now {b['start']:%-I:%M %p} "
                            f"({'+' if d > 0 else ''}{d} min)", "source": "Google Routes (live)"})
    return changes
