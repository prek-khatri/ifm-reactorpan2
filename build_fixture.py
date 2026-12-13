"""Save one trip as a test-data file the UI reads. Uses the API cache, so re-running costs nothing.

  python build_fixture.py   ->  fixtures/sunnyvale_scu.json
"""
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from wt.plan import plan
from wt.places import closes_after, CALLS
from wt.facts import conditions
from wt.core import haversine

TZ = ZoneInfo("America/Los_Angeles")
TRIP = {"id": "sunnyvale_scu", "origin": "880 W Maude Ave, Sunnyvale, CA 94085",
        "destination": "Santa Clara University, Santa Clara, CA", "depart": datetime(2026, 12, 13, 19, 0, tzinfo=TZ)}
SAME_START_MIN = 10
CLIPS = {  # PAN 2 clips already made for this trip
    "google": {"src": "clips/google_sunnyvale.mp4", "start_photo": "Real photo of Sunnyvale Caltrain platform (CC0, Wikimedia)",
               "prompt": "Time-lapse of this Caltrain station platform from late afternoon into night. The daylight fades and the sky "
                         "turns dark. The platform lamps switch on, casting pools of light on the empty platform. The train pulls away "
                         "and leaves. The station building on the right goes dark, its windows unlit, nothing open. It is a clear, cold "
                         "night. The platform is quiet and nearly empty. Static camera at eye level on the platform, one continuous shot.",
               "seed": 1000, "seconds": 10},
    "pick": {"src": "clips/pick_bus.mp4", "start_photo": "No photo: generic bus interior",
             "prompt": "Night, 7:30 PM, seen from a seated passenger inside a brightly lit city bus. Warm interior lights, a few other "
                       "passengers sitting calmly. Through the windows, lit shops and street lights of a suburban main road slide past. "
                       "The bus drives steadily forward. Camera at seated eye level looking toward the front of the bus, one continuous shot.",
             "seed": 1000, "seconds": 10},
}


def t(d):
    return d.strftime("%-I:%M %p")


def route_view(r):
    it = r["itin"]
    used = {}
    points = []
    for p, cover in zip(r["points"], r["cover"]):
        name = cover[0][1] if cover else None
        points.append({"lat": p["lat"], "lng": p["lng"], "time": t(p["t"]), "kind": p["kind"], "stuck": not cover,
                       "open_nearby": name, "meters": cover[0][0] if cover else None})
        if name and name not in used:
            pl = next(x for x in r["places"] if x["name"] == name)
            left = closes_after(pl, p["t"])
            used[name] = {"name": name, "type": (pl["type"] or "").replace("_", " "), "lat": pl["lat"], "lng": pl["lng"],
                          "seen_at": t(p["t"]), "open_until": t(p["t"] + timedelta(minutes=left)) if left else None}
    segs = [{"kind": s["kind"], "start": t(s["start"]), "end": t(s["end"]),
             "minutes": round((s["end"] - s["start"]).total_seconds() / 60),
             "line": s.get("line"), "from": s.get("from"), "to": s.get("to"), "stop": s.get("stop"),
             "path": [list(x) for x in s.get("points", [])] or ([[s["lat"], s["lng"]]] if s.get("lat") else [])}
            for s in it["segments"]]
    return {"leave": t(it["leave"]), "arrive": t(it["arrive"]),
            "minutes": round((it["arrive"] - it["leave"]).total_seconds() / 60),
            "stuck_outside_min": r["stuck"], "segments": segs, "points": points, "open_places": list(used.values()),
            "_leave_dt": it["leave"]}


def main():
    routes, _ = plan(TRIP["origin"], TRIP["destination"], TRIP["depart"])
    views = [route_view(r) for r in routes]
    google = views[0]
    same = [v for v in views[1:] if abs((v["_leave_dt"] - google["_leave_dt"]).total_seconds()) <= SAME_START_MIN * 60
            and round(v["stuck_outside_min"]) < round(google["stuck_outside_min"])]
    pick = min(same, key=lambda v: (v["stuck_outside_min"], v["minutes"])) if same else None
    wait = next((s for s in routes[0]["itin"]["segments"] if s["kind"] == "wait"), None)
    facts = conditions(wait["lat"], wait["lng"], wait["start"]) if wait else None
    for v in views:
        v.pop("_leave_dt")
    google["preview"] = {**CLIPS["google"], "moment": f"Waiting at {wait['stop']} Caltrain, {t(wait['start'])}–{t(wait['end'])}"} if wait else None
    if pick:
        pick["preview"] = {**CLIPS["pick"], "moment": "Staying on the bus: no transfer, no platform wait"}
    out = {"trip": {**TRIP, "depart": TRIP["depart"].isoformat()}, "facts": facts, "google": google, "pick": pick,
           "others": [v for v in views[1:] if v is not pick],
           "note": "Saved test data. Routes: Google Routes API. Open places + hours: Google Places API (New). "
                   "Weather/darkness: Open-Meteo. Clips: PAN 2 (FastPAN2 on Reactor), simulated, not live footage."}
    Path("fixtures").mkdir(exist_ok=True)
    Path("fixtures/sunnyvale_scu.json").write_text(json.dumps(out, indent=1, default=str))
    print(f"saved fixtures/sunnyvale_scu.json · Google {google['stuck_outside_min']} min vs pick "
          f"{pick['stuck_outside_min'] if pick else '-'} min · Places calls: {CALLS['paid']} paid, {CALLS['cached']} cached")


if __name__ == "__main__":
    main()
