"""Stopwise: Google's route vs ours, and a PAN 2 preview of every place you'd be stuck outside.
(server.py shows this as a web page with a map.)

  .venv/bin/python run_case.py                     # live routes + weather; attach previews that already exist (free)
  .venv/bin/python run_case.py --make=pick:0       # make one missing preview (~$0.04): route pick|google, stretch index
  .venv/bin/python run_case.py --generate          # make every missing preview
  .venv/bin/python run_case.py --cached            # no live calls at all
  options: --from="..." --to="..." --time=19:00 [--date=2026-12-14] [--mode=walk]

  1. Routes    Google Routes: default answer + bus/train/rail searches (or walking routes), same departure.
  2. Score     Minutes stuck outside: walking or waiting with no place open within 100 m at that minute (Google Places hours).
  3. Pick      Leaves within 10 min of Google's and is strictly better (Stride's rule); else Google's is already best.
  4. Places    For each route, every stretch stuck outside: the street you walk or the stop you stand at, and when.
  5. Preview   PAN 2 clip of that spot from a real photo (Street View / Google Maps / a check-in photo), simulated to
               your minute; the last frame is the "at your time" still. Calm, factual prompt.
  6. Check     Vision model answers yes/no about the frames; code decides; failures logged to out/failures.jsonl.
  7. Alerts    Real data and check-ins only, plus a live re-fetch of the route that reports changed times.
"""
import json, sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from wt import core, checkin
from wt.plan import plan, pick, stretches, bearing
from wt.places import CALLS as PLACES_CALLS
from wt.facts import conditions
from wt.scene import nearby_status, stop_prompt, street_prompt, street_of
from wt.photo import place_photo, street_view, CALLS as PHOTO_CALLS
from wt.alerts import alerts, recheck

TZ = ZoneInfo("America/Los_Angeles")
CASE = {"id": "sunnyvale_scu", "origin": "880 W Maude Ave, Sunnyvale, CA 94085",
        "destination": "Santa Clara University, Santa Clara, CA",
        "depart": datetime(2026, 12, 13, 19, 0, tzinfo=TZ)}   # tonight, ready to leave at 7:00 PM
MODE, MAKE = "transit", None
for a in sys.argv[1:]:
    k, _, v = a.lstrip("-").partition("=")
    if k == "from" and v and v != CASE["origin"]:
        CASE.update(origin=v, id="custom")
    elif k == "to" and v and v != CASE["destination"]:
        CASE.update(destination=v, id="custom")
    elif k == "time" and v:
        hh, mm = v.split(":")
        CASE["depart"] = CASE["depart"].replace(hour=int(hh), minute=int(mm))
    elif k == "date" and v:
        y, m, d = map(int, v.split("-"))
        CASE["depart"] = CASE["depart"].replace(year=y, month=m, day=d)
        CASE["date_given"] = True
    elif k == "mode" and v:
        MODE = v
        CASE["id"] += "_walk" if v == "walk" else ""
    elif k == "make" and v:
        MAKE = (v.split(":")[0], int(v.split(":")[1]))
SECONDS, SEED = 10, 1000
OUT = Path("out/case") / CASE["id"]
FAILURES = Path("out/failures.jsonl")
GENERATE, CACHED = "--generate" in sys.argv, "--cached" in sys.argv
AUTO = "--no-previews" not in sys.argv and not CACHED   # make the Stopwise route's previews automatically
if not CACHED:
    core.FRESH.update({"routes", "meteo"})   # live transit times and weather; Places hours come from cache when we have them

QUESTIONS = {
    "evening": "By the last frame, is it evening or night (darker sky, artificial lights on)?",
    "continuous": "Do the frames look like one continuous shot, with no jumps, morphing or melting objects?",
    "persistent": "Do the main objects (shelter, poles, signs, buildings) keep the same shape and place across frames?",
    "same_place": "Is it recognisably the same place as the REFERENCE photo (same structures)?",
    "vehicles_possible": "Is every vehicle shown in a physically possible place (trains only on rail tracks, buses and cars only on roads)?",
    "calm": "Is the scene free of anything alarming that the prompt did not ask for (fire, crashes, threatening figures)?",
}


def t(d):
    return d.strftime("%-I:%M %p")


def mins(a, b):
    return round((b - a).total_seconds() / 60)


def legs(it):
    out = []
    for s in it["segments"]:
        m = mins(s["start"], s["end"])
        out.append(f"walk {m} min" if s["kind"] == "walk" else f"wait {m} min" if s["kind"] == "wait"
                   else f"{s.get('line')} {s['from']} → {s['to']} ({m} min)")
    return " → ".join(out)


def next_ride(route, after):
    return next((s for s in route["itin"]["segments"] if s["kind"] == "ride" and s["start"] >= after), None)


def stretch_scene(route, st):
    """One stretch stuck outside: the stop you stand at, or the street you walk, at the minute you're there."""
    when = st["start"]
    f = conditions(st["lat"], st["lng"], when)
    open_, closed = nearby_status(st["lat"], st["lng"], when, route["places"])
    if st["kind"] == "wait":
        nxt = next_ride(route, when)
        train = bool(nxt and (nxt.get("vehicle") or "").endswith("RAIL"))
        name = st["where"]
        label = f"Waiting at {name} {'station' if train else 'stop'} for {nxt.get('line') if nxt else 'the next ride'}"
    elif st["kind"] in ("board", "alight"):
        train = (st.get("vehicle") or "").endswith("RAIL")
        name = st["where"]
        what = f"{'train' if train else 'bus'} {st.get('line') or ''}".strip()
        label = f"Board {what} at {name}" if st["kind"] == "board" else f"Get off {what} at {name}"
    else:
        train = False
        name = (st["where"] or "").split(" toward ")[0] or street_of(st["lat"], st["lng"], route["places"]) or f"{st['lat']:.4f},{st['lng']:.4f}"
        label = f"Walking along {name}"
    ci, ci_photo, n_ci = checkin.merged(name, when)
    night_photo = False
    if ci_photo:          # a photo from someone who was there at this time of day beats an older Google photo
        photo = {"path": ci_photo["path"], "kind": "check-in photo", "author": "check-in" + (" (demo)" if ci_photo["demo"] else ""),
                 "source": f"Check-in photo at {name}, {ci_photo['at']:%a %-I:%M %p}"}
        night_photo = f["dark"]
    elif st["kind"] in ("wait", "board", "alight"):
        # a photo of the stop itself from Google Maps; plain kerbside stops have none, so use Street View there
        photo = place_photo(f"{name} {'station' if train else 'bus stop'}", st["lat"], st["lng"]) or street_view(st["lat"], st["lng"])
    else:
        path = st["path"]
        # face the way the street runs where you are (start-to-end of a walk can cut across a block and face a wall)
        if len(path) > 1:
            k = min(range(len(path)), key=lambda j: (path[j][0] - st["lat"]) ** 2 + (path[j][1] - st["lng"]) ** 2)
            heading = bearing(path[max(k - 1, 0)], path[min(k + 1, len(path) - 1)])
        else:
            heading = None
        photo = street_view(st["lat"], st["lng"], heading)
    if st["kind"] in ("wait", "board", "alight"):
        prompt, because = stop_prompt(name, when, f, open_, ci, night_photo, train=train)
    else:
        prompt, because = street_prompt(name, when, f, open_, ci, night_photo)
    return {"kind": st["kind"], "seg": st.get("seg"), "where": name, "label": label, "time": t(when), "until": t(st["end"]),
            "minutes": st["minutes"], "lat": st["lat"], "lng": st["lng"], "facts": f,
            "open_nearby": open_[:3], "closed_nearby": closed[:3], "suggest": suggestions(route, st["lat"], st["lng"], when),
            "stuck_min": st.get("stuck_min", st["minutes"]),
            "open_within_100": any(o["m"] <= 100 for o in open_),
            "photo": photo, "prompt": prompt if photo else None, "because": because, "clip": None,
            "checkins": {"count": n_ci, "answers": {k: {**v, "at": v["at"].isoformat()} for k, v in ci.items()}}}


def suggestions(route, lat, lng, when, within=300):
    """Places open at that minute within ~4 min walk, nearest first, with when they close (Google Places hours)."""
    from wt.places import open_at, closes_after
    from wt.core import haversine
    out = []
    for pl in route["places"]:
        d = haversine(lat, lng, pl["lat"], pl["lng"])
        if d <= within and open_at(pl, when):
            left = closes_after(pl, when)
            out.append({"name": pl["name"], "type": (pl.get("type") or "place").replace("_", " "), "m": round(d),
                        "walk_min": max(1, round(d / 80)), "lat": pl["lat"], "lng": pl["lng"],
                        "open_until": "24 hours" if left and left >= 24 * 60 else t(when + timedelta(minutes=left)) if left else None})
    return sorted(out, key=lambda x: x["m"])[:4]


WALK_CHECK_MAX_MIN = 40  # the walking suggestion checks open places only for walks up to this long
WALK_SPLIT_MIN = 4      # walks this long are split by street
MAX_WALK_STEPS = 4      # at most this many images for one walk (cost)


def trip_steps(route):
    """Every step where you're outside: each walk, each stop you wait at, board at or get off at, with the minute."""
    segs = route["itin"]["segments"]
    out = []

    def stuck_between(a, b):
        return round(sum(p["secs"] for p, c in zip(route["points"], route["cover"]) if a <= p["t"] < b and not c) / 60, 1)

    for i, sg in enumerate(segs):
        m = (sg["end"] - sg["start"]).total_seconds() / 60
        if sg["kind"] == "walk" and sg["points"] and m >= 0.5:
            sp = [p_ for p_ in route["points"] if p_["kind"] == "walk" and sg["start"] <= p_["t"] < sg["end"]]
            if not sp:
                pts = sg["points"]
                out.append({"kind": "walk", "seg": i, "where": (sg.get("streets") or [None])[0], "start": sg["start"], "end": sg["end"],
                            "minutes": round(m, 1), "lat": pts[len(pts) // 2][0], "lng": pts[len(pts) // 2][1], "path": pts,
                            "stuck_min": stuck_between(sg["start"], sg["end"])})
                continue
            # A long walk is one step per street (each gets its own image); a short one is a single step.
            street = lambda p_: (p_["where"] or "").split(" toward ")[0]
            runs = [[sp[0]]]
            for p_ in sp[1:]:
                if m >= WALK_SPLIT_MIN and street(p_) != street(runs[-1][0]):
                    runs.append([p_])
                else:
                    runs[-1].append(p_)
            run_min = lambda r: sum(x["secs"] for x in r) / 60
            # fold the shortest street into its neighbour until every step is at least a minute and there are few enough
            while len(runs) > 1 and (len(runs) > MAX_WALK_STEPS or min(run_min(r) for r in runs) < 1):
                k = min(range(len(runs)), key=lambda j: run_min(runs[j]))
                if k == 0:
                    runs[0:2] = [runs[0] + runs[1]]
                else:
                    runs[k - 1:k + 1] = [runs[k - 1] + runs[k]]
            for n, run in enumerate(runs):
                a = sg["start"] if n == 0 else run[0]["t"]
                b = runs[n + 1][0]["t"] if n + 1 < len(runs) else sg["end"]
                mid = run[len(run) // 2]
                out.append({"kind": "walk", "seg": i, "where": mid["where"], "start": a, "end": b,
                            "minutes": round((b - a).total_seconds() / 60, 1), "lat": mid["lat"], "lng": mid["lng"],
                            "path": [(x["lat"], x["lng"]) for x in run], "stuck_min": stuck_between(a, b)})
        elif sg["kind"] == "wait":
            out.append({"kind": "wait", "seg": i, "where": sg["stop"], "start": sg["start"], "end": sg["end"], "minutes": round(m, 1),
                        "lat": sg["lat"], "lng": sg["lng"], "path": [], "stuck_min": stuck_between(sg["start"], sg["end"])})
        elif sg["kind"] == "ride":
            if not (i and segs[i - 1]["kind"] == "wait"):
                out.append({"kind": "board", "seg": i, "where": sg["from"], "start": sg["start"], "end": sg["start"], "minutes": 0,
                            "lat": sg["from_lat"], "lng": sg["from_lng"], "path": [], "line": sg.get("line"),
                            "vehicle": sg.get("vehicle"), "stuck_min": 0})
            out.append({"kind": "alight", "seg": i, "where": sg["to"], "start": sg["end"], "end": sg["end"], "minutes": 0,
                        "lat": sg["to_lat"], "lng": sg["to_lng"], "path": [], "line": sg.get("line"),
                        "vehicle": sg.get("vehicle"), "stuck_min": 0})
    return out


def simulate(sc, make):
    """Attach the clip for this exact prompt + photo + seed; make it only if `make`. Checks are cached per clip."""
    from wt.simulate import generate, grab, check, clip_folder
    start = sc["photo"]["path"]
    if not make and not (clip_folder(sc["prompt"], start, SECONDS, SEED) / "output.mp4").exists():
        return None
    res = generate(sc["prompt"], start, SECONDS, seed=SEED)
    folder = Path(res["folder"])
    frames = grab(folder / "output.mp4", folder)
    qs = dict(QUESTIONS)
    if not sc["facts"]["dark"]:
        qs.pop("evening")
    if sc["facts"]["raining"]:
        qs["wet"] = "Is the ground wet or is rain visible?"
    else:
        qs["dry"] = "In the last frame, is the ground dry (no puddles, wet shine or rain)?"
    sun_h, sun_m = map(int, sc["facts"]["sunset"].split(":"))
    th, tm = datetime.strptime(sc["time"], "%I:%M %p").hour, datetime.strptime(sc["time"], "%I:%M %p").minute
    if sc["facts"]["dark"] and ((th * 60 + tm) - (sun_h * 60 + sun_m)) % (24 * 60) >= 60:   # after midnight counts too
        qs["fully_dark"] = "Does the last frame look like night (sky dark, lights clearly on), rather than dusk with daylight still in the sky?"
    saved = folder / "checks.json"
    prev = json.loads(saved.read_text()) if saved.exists() else None
    fresh = not (prev and prev["questions"] == qs)
    if fresh:
        ans, model = check(frames, qs, reference=start)
        saved.write_text(json.dumps({"questions": qs, "answers": ans, "model": model}, indent=1))
    else:
        ans, model = prev["answers"], prev["model"]
    passed = [k for k, v in ans.items() if v.get("answer") == "yes"]
    failed = [k for k in qs if k not in passed]
    if failed and fresh:
        FAILURES.parent.mkdir(exist_ok=True)
        with FAILURES.open("a") as fh:
            fh.write(json.dumps({"at": datetime.now(TZ).isoformat(timespec="seconds"), "case": CASE["id"],
                                 "where": sc["where"], "clip": str(folder), "seed": SEED, "failed": failed,
                                 "why": {k: ans.get(k, {}).get("why") for k in failed}, "prompt": sc["prompt"]}) + "\n")
    return {**res, "frames": [str(p) for p in frames], "check_model": model, "questions": qs, "answers": ans,
            "passed": f"{len(passed)}/{len(qs)}", "failed": failed}


def geometry(route):
    """What the map needs: each leg's line, each sampled minute (stuck or not), and the open places that cover you."""
    segs = [{"kind": x["kind"], "line": x.get("line"), "vehicle": x.get("vehicle"), "from": x.get("from"), "to": x.get("to"),
             "stop": x.get("stop"), "start": t(x["start"]), "end": t(x["end"]), "minutes": mins(x["start"], x["end"]),
             "coords": [list(c) for c in x.get("points", [])] or ([[x["lat"], x["lng"]]] if x.get("lat") else [])}
            for x in route["itin"]["segments"]]
    pts, used = [], {}
    for p_, c in zip(route["points"], route["cover"]):
        pts.append({"lat": p_["lat"], "lng": p_["lng"], "t": t(p_["t"]), "stuck": not c, "near": c[0][1] if c else None})
        if c and c[0][1] not in used:
            pl = next(x for x in route["places"] if x["name"] == c[0][1])
            from wt.places import closes_after
            left = closes_after(pl, p_["t"])
            used[pl["name"]] = {"name": pl["name"], "type": (pl.get("type") or "").replace("_", " "), "lat": pl["lat"],
                                "lng": pl["lng"], "open_until": t(p_["t"] + timedelta(minutes=left)) if left else None}
    return segs, pts, list(used.values())


def build(route, role, google, previews=True):
    """previews=False (Google's card): the plain trip only, no PAN 2 spots, no photo lookups."""
    it = route["itin"]
    segs, pts, open_places = geometry(route)
    scenes = [stretch_scene(route, st) for st in trip_steps(route)] if previews else []
    # The simulated view at your time IS the product: make every missing preview on this route, in parallel.
    from concurrent.futures import ThreadPoolExecutor

    def one(i_sc):
        i, sc = i_sc
        try:
            sc["clip"] = simulate(sc, AUTO or GENERATE or MAKE == (role, i))
        except Exception as e:           # one failed preview never breaks the trip; the real photo shows instead
            sc["clip"], sc["preview_error"] = None, str(e)[:200]
    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(one, [(i, sc) for i, sc in enumerate(scenes) if sc["prompt"]]))
    return {"role": role, "label": "Google · fastest" if role == "google" else
            ("Stopwise · same as Google" if route is google else "Stopwise · most open"), "same_as_google": route is google,
            "leave": t(it["leave"]), "arrive": t(it["arrive"]), "minutes": mins(it["leave"], it["arrive"]),
            "legs": legs(it), "stuck_outside_min": route["stuck"], "source": route["source"],
            "segments": segs, "points": pts, "open_places": open_places, "stretches": scenes}


def walk_suggestion():
    """Walking as a suggestion: the same trip on foot, plain (no PAN 2), so the rider can compare."""
    try:
        from wt.routes import fetch_routes, build_itinerary
        first = build_itinerary(fetch_routes(CASE["origin"], CASE["destination"], CASE["depart"], None, "WALK")[0], CASE["depart"])
        if mins(first["leave"], first["arrive"]) <= WALK_CHECK_MAX_MIN:     # short enough to check every minute (Places cost)
            wr, _ = plan(CASE["origin"], CASE["destination"], CASE["depart"], "walk")
            wb = pick(wr) or wr[0]
        else:                                                                # too long: show the time only
            wb = {"itin": first, "points": [], "cover": [], "places": [], "stuck": None}
        wsegs, wpts, wopen = geometry(wb)
        walk = {"leave": t(wb["itin"]["leave"]), "arrive": t(wb["itin"]["arrive"]),
                "minutes": mins(wb["itin"]["leave"], wb["itin"]["arrive"]), "stuck_outside_min": wb["stuck"],
                "segments": wsegs, "points": wpts, "open_places": wopen, "stretches": [],
                "streets": [x.split(" toward ")[0] for sg in wb["itin"]["segments"] for x in sg.get("streets") or []]}
        if wb.get("points"):        # street by street: time, minutes with nothing open, street lights
            from wt.lights import count
            by, tot, n = [], 0, 0
            for st in trip_steps(wb):
                if st["kind"] != "walk":
                    continue
                pth = st["path"]; k = len(pth) // 2
                head = bearing(pth[max(k - 1, 0)], pth[min(k + 1, len(pth) - 1)]) if len(pth) > 1 else None
                try:
                    c = count(st["lat"], st["lng"], head) or {}
                except Exception:
                    c = {}
                by.append({"street": (st["where"] or "").split(" toward ")[0], "start": t(st["start"]), "minutes": st["minutes"],
                           "stuck_min": st["stuck_min"], "street_lights": c.get("street_lights"), "shop_lighting": c.get("shop_lighting")})
                if c.get("street_lights") is not None:
                    tot += c["street_lights"]; n += 1
            walk["by_street"], walk["lights"] = by, {"total": tot, "counted": n, "spots": len(by)}
        print(f"[WALK]   {walk['leave']}–{walk['arrive']} ({walk['minutes']} min) · stuck outside {walk['stuck_outside_min']} min")
        return walk
    except Exception as e:      # the walking suggestion is extra: never let it break the trip
        print(f"[WALK]   not available: {str(e)[:120]}")
        return None


def summary(r):
    """A route as the page needs it, plain (no PAN 2): times, legs, minutes outside, map lines, street lights."""
    from wt.lights import add_lights
    it = r["itin"]
    segs, pts, opn = geometry(r)
    out = {"leave": t(it["leave"]), "arrive": t(it["arrive"]), "minutes": mins(it["leave"], it["arrive"]), "legs": legs(it),
           "stuck_outside_min": r["stuck"], "segments": segs, "points": pts, "open_places": opn, "stretches": []}
    add_lights(out, light_spots(r))
    return out


def light_spots(r):
    """Where to count street lights on a route: each street of each walk, each wait, each stop you board or leave at."""
    out = []
    for st in trip_steps(r):
        head = None
        if st["kind"] == "walk" and len(st["path"]) > 1:
            pth = st["path"]; k = len(pth) // 2
            head = bearing(pth[max(k - 1, 0)], pth[min(k + 1, len(pth) - 1)])
        out.append({"kind": st["kind"], "lat": st["lat"], "lng": st["lng"], "time": t(st["start"]), "heading": head,
                    "label": ("Walk along " if st["kind"] == "walk" else "") + (st["where"] or "").split(" toward ")[0]})
    return out


def per_spot(s):
    lt = s.get("lights") or {}
    return lt["total"] / lt["counted"] if lt.get("counted") else 0


SCORE_TOP = 4            # score at most this many qualifying routes (fewest minutes outside first): lighting costs photos
TIME_PTS_PER_MIN = 0.2   # 5 extra minutes of trip = 1 point
LIGHT_PTS = 0.0          # off: lamp counts from photos proved unreliable (same spot: 0 vs 2 by camera direction), so they never rank routes


def alternatives(routes, google, ours):
    """Stride's decision, made visible, with the balanced default.

    Who competes (Stride's rule): leave within SAME_START_MIN of Google and have strictly fewer (whole) minutes with
    nothing open. Among those, lowest score wins:
        score = minutes outside with nothing open + light gap (after dark) + 0.2 x extra trip minutes vs the fastest.
    The best-lit route is offered as a suggestion when it isn't the default.
    """
    from wt.plan import SAME_START_MIN
    g_leave = google["itin"]["leave"]
    ok = lambda r: abs((r["itin"]["leave"] - g_leave).total_seconds()) <= SAME_START_MIN * 60
    better = sorted([r for r in routes[1:] if ok(r) and round(r["stuck"]) < round(google["stuck"])],
                    key=lambda r: (r["stuck"], r["itin"]["arrive"]))[:SCORE_TOP]
    p0 = google["points"][0] if google["points"] else None
    dark = bool(p0) and conditions(p0["lat"], p0["lng"], g_leave)["dark"]   # street lights only matter after dark
    sums, scores = {}, {}
    if better:
        for r in better:
            sums[id(r)] = summary(r)
        fastest = min(sums[id(r)]["minutes"] for r in better)
        top_light = max(per_spot(sums[id(r)]) for r in better)
        for r in better:
            sm = sums[id(r)]
            parts = {"outside": round(r["stuck"], 1),
                     "light": round(LIGHT_PTS * (top_light - per_spot(sm)), 1) if dark else 0.0,
                     "time": round(TIME_PTS_PER_MIN * (sm["minutes"] - fastest), 1)}
            scores[id(r)] = {**parts, "total": round(sum(parts.values()), 1)}
            sm["score"] = scores[id(r)]
        best = min(better, key=lambda r: (scores[id(r)]["total"], r["itin"]["arrive"]))
        best["label"] = "Stopwise pick"
        ours = best
    others = []
    if better:
        lit = max(better, key=lambda r: per_spot(sums[id(r)]))
        if dark and lit is not ours and per_spot(sums[id(lit)]) > per_spot(sums[id(ours)]):
            sums[id(lit)]["best_lit"] = True
            others.append(sums[id(lit)])
        for r in sorted(better, key=lambda r: scores[id(r)]["total"]):
            if r is not ours and sums[id(r)] not in others and len(others) < 2:
                others.append(sums[id(r)])
    compared = [{"leave": t(r["itin"]["leave"]), "arrive": t(r["itin"]["arrive"]), "legs": legs(r["itin"]),
                 "stuck": r["stuck"], "minutes": mins(r["itin"]["leave"], r["itin"]["arrive"]),
                 "same_start": ok(r), "fewer_than_google": round(r["stuck"]) < round(google["stuck"]),
                 "lights": round(per_spot(sums[id(r)]), 1) if id(r) in sums else None,
                 "score": scores.get(id(r)), "role": "google" if r is google else "pick" if r is ours else ""}
                for r in routes]
    compared.sort(key=lambda c: (c["role"] != "google", c["role"] != "pick", c["score"] is None,
                                 (c["score"] or {}).get("total", 0), not c["same_start"], c["stuck"]))
    return ours, {"routes": compared, "dark": dark, "same_start_min": SAME_START_MIN,
                  "weights": {"time_pts_per_min": TIME_PTS_PER_MIN, "light_pts": LIGHT_PTS, "scored_top": SCORE_TOP}}, others


def main():
    # A time that has already passed today means the next one: tomorrow at that time (transit times need a future departure).
    if not CASE.pop("date_given", False) and CASE["depart"] < datetime.now(TZ):
        CASE["depart"] += timedelta(days=1)
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"TRIP  {CASE['origin']}  →  {CASE['destination']}  ({MODE})")
    print(f"      ready {CASE['depart']:%a %b %-d, %-I:%M %p} · data: {'cache only' if CACHED else 'LIVE routes + weather'}\n")
    routes, _ = plan(CASE["origin"], CASE["destination"], CASE["depart"], MODE)
    google, ours = routes[0], pick(routes)
    ours, compared, others = alternatives(routes, google, ours)
    # Google's card is the plain trip; PAN 2 spots are only for Stopwise's route (Google's own if it's already best)
    out = {"google": build(google, "google", google, previews=False), "pick": build(ours or google, "pick", google)}
    # Google's own options, the way Maps lists them (fastest first). Plain: line, legs and times only, no PAN 2.
    opts = [r for r in routes if r["source"] == routes[0]["source"]]
    opts.sort(key=lambda r: (r is not google, r["itin"]["arrive"]))
    out_opts = []
    for r in opts:
        it = r["itin"]
        segs, _, _ = geometry(r)
        out_opts.append({"leave": t(it["leave"]), "arrive": t(it["arrive"]), "minutes": mins(it["leave"], it["arrive"]),
                         "legs": legs(it), "stuck_outside_min": r["stuck"], "segments": segs, "is_google_first": r is google})
    walk = walk_suggestion() if MODE == "transit" else None
    from wt.lights import add_lights          # street lights at every walking and standing spot, on both routes
    plan_route = {"google": google, "pick": ours or google}
    for role, r in out.items():   # same way for both: street by street, stop by stop
        lt = add_lights(r, None if r["stretches"] else light_spots(plan_route[role]))
        print(f"[LIGHTS] {role}: {lt['total']} street lights across {lt['counted']} of {lt['spots']} walking/standing spots")
    for role, r in out.items():
        print(f"[{role.upper()}] {r['leave']}–{r['arrive']} ({r['minutes']} min) · stuck outside {r['stuck_outside_min']} min · {r['legs']}")
        for i, sc in enumerate(r["stretches"]):  # (Google's card has none)
            c = sc["clip"]
            print(f"   {i}: {sc['time']}–{sc['until']} {sc['label']} ({sc['minutes']} min) · "
                  f"{'photo: ' + sc['photo']['source'] if sc['photo'] else 'no photo'} · "
                  f"{('preview ' + c['passed'] + (' (made now)' if not c['reused'] else '')) if c else ('no preview yet' if sc['prompt'] else '')}")
    if not ours:
        print("No route leaving at the same time has fewer minutes stuck outside: Google's is already the best.")
    focus = ours or google
    first = out["pick"]["stretches"]
    f0 = first[0]["facts"] if first else conditions(focus["points"][0]["lat"], focus["points"][0]["lng"], focus["itin"]["leave"])
    al = alerts(focus, f0, focus["points"][0]["lat"], focus["points"][0]["lng"]) if focus["points"] else []
    for r in out.values():
        for sc in r["stretches"]:
            at_spot = datetime.strptime(sc["time"], "%I:%M %p").replace(
                year=CASE["depart"].year, month=CASE["depart"].month, day=CASE["depart"].day, tzinfo=TZ)
            for k, v in sc["checkins"]["answers"].items():
                age = checkin.ago(datetime.fromisoformat(v["at"]), at_spot)
                al.append({"kind": "checkin", "source": "check-in", "where": sc["where"],
                           "text": f"{sc['where']}: {checkin.LABEL[k]} {v['value']} (checked in {age}{', demo' if v['demo'] else ''})"})
    rc = [] if CACHED or MODE == "walk" else recheck(CASE["origin"], CASE["destination"], CASE["depart"], focus)
    for a_ in al + rc:
        print(f"   • {a_['text']}  [{a_['source']}]")
    print(f"Places searches: {PLACES_CALLS['paid']} paid · photo lookups: {PHOTO_CALLS['paid']} paid")
    report = {"case": {**CASE, "depart": CASE["depart"].isoformat()}, "mode": MODE, "live": not CACHED,
              "routes_compared": len(routes), "routes": out, "google_options": out_opts, "walk": walk, "compared": compared, "others": others, "alerts": al, "recheck": rc,
              "one_number": {"fewer_min_stuck_outside": round(google["stuck"] - ours["stuck"], 1),
                             "extra_trip_min": mins(google["itin"]["arrive"], ours["itin"]["arrive"])} if ours else None,
              "label": "PAN 2 clips are simulated previews built from the facts listed, not live footage or advice."}
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))
    print(f"Report: {OUT / 'report.json'}")


if __name__ == "__main__":
    main()
