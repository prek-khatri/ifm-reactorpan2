"""One end-to-end test case, no UI.

  python test_case.py            # dry run: routes, facts, options, PAN 2 prompts (no PAN 2 credits)
  python test_case.py --generate # also make the two option clips (~$0.08) and run the checks
"""
import json, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from wt.plan import plan, worst_wait, options_at
from wt.facts import conditions

TZ = ZoneInfo("America/Los_Angeles")
ORIGIN = "220 Montgomery St, San Francisco, CA"
DEST = "UCSF Parnassus, 505 Parnassus Ave, San Francisco, CA"
DEPART = datetime(2026, 12, 13, 21, 30, tzinfo=TZ)   # tonight, 9:30 PM
for a in sys.argv:                                   # overrides: --dest="..." --time=23:30
    if a.startswith("--dest="):
        DEST = a.split("=", 1)[1]
    if a.startswith("--origin="):
        ORIGIN = a.split("=", 1)[1]
    if a.startswith("--time="):
        hh, mm = a.split("=", 1)[1].split(":")
        DEPART = DEPART.replace(hour=int(hh), minute=int(mm))
NIGHT_FRAME = Path("out/test2_timelapse/last_frame.png")  # PAN 2's night version of a nearby street
OUT = Path("out/case1")


def line(s=""):
    print(s)


def prompt_a(stop, f, minutes):
    weather = "Light rain falls and the pavement is wet." if f["raining"] else f"The sky is {f['sky']}, the pavement is dry."
    return (f"Night street at {stop['start']:%-I:%M %p}, {'dark, ' if f['dark'] else ''}{f['temp_c']:.0f} degrees. {weather} "
            f"Seen from the eyes of someone waiting at a bus stop on the sidewalk. The shops along the street are closed, windows dark. "
            f"Cars pass occasionally; no bus arrives. Time passes slowly. Static camera at eye level from the sidewalk, "
            f"one continuous shot.")


def prompt_b(stop, f, b):
    weather = "Light rain falls and the pavement is wet." if f["raining"] else f"The sky is {f['sky']}."
    kind = (b["type"] or "shop").replace("_", " ")
    return (f"Night street at {stop['start']:%-I:%M %p}. {weather} The camera walks along the sidewalk toward a "
            f"brightly lit, open {kind} with glowing windows, pushes open the glass door and steps inside into the warm, "
            f"dry, well-lit interior. Handheld camera at eye level, walking forward, one continuous shot.")


def route_json(r):
    it = r["itin"]
    segs = [{"kind": s["kind"], "start": f"{s['start']:%-I:%M %p}", "end": f"{s['end']:%-I:%M %p}",
             "minutes": round((s["end"] - s["start"]).total_seconds() / 60),
             "label": s.get("stop") or (f"{s.get('line')} {s.get('from')} → {s.get('to')}" if s["kind"] == "ride" else ""),
             "points": [list(p) for p in s.get("points", [])] or ([[s["lat"], s["lng"]]] if s.get("lat") else [])}
            for s in it["segments"]]
    pts = [{"lat": p["lat"], "lng": p["lng"], "t": f"{p['t']:%-I:%M %p}", "kind": p["kind"],
            "stuck": not c, "near": c[0][1] if c else None} for p, c in zip(r["points"], r["cover"])]
    return {"label": r["label"], "stuck_outside_min": r["stuck"], "leave": f"{it['leave']:%-I:%M %p}",
            "arrive": f"{it['arrive']:%-I:%M %p}", "minutes": round((it["arrive"] - it["leave"]).total_seconds() / 60),
            "segments": segs, "points": pts}


def main(generate):
    OUT.mkdir(parents=True, exist_ok=True)
    line(f"TRIP  {ORIGIN}  ->  {DEST}   leaving {DEPART:%a %b %-d, %-I:%M %p}\n")
    routes, searches = plan(ORIGIN, DEST, DEPART)
    from wt.places import CALLS
    line(f"Google returned {len(routes)} routes · Places searches: {CALLS['paid']} paid, {CALLS['cached']} from cache\n")
    for r in routes:
        it = r["itin"]
        mins = round((it["arrive"] - it["leave"]).total_seconds() / 60)
        legs = " → ".join(
            f"walk {round((s['end'] - s['start']).total_seconds() / 60)}m" if s["kind"] == "walk" else
            f"wait {round((s['end'] - s['start']).total_seconds() / 60)}m @ {s['stop']}" if s["kind"] == "wait" else
            f"{s.get('line')} {s['from']}→{s['to']}" for s in it["segments"])
        line(f"[{r['label']}] {it['leave']:%-I:%M}–{it['arrive']:%-I:%M %p} ({mins} min) · "
             f"STUCK OUTSIDE {r['stuck']} min · open places found {len(r['places'])}")
        line(f"    {legs}")
    line()

    google = routes[0]
    ww = worst_wait(google)
    if not ww:
        line("Google's route has no wait with nothing open nearby. Nothing to simulate for this trip.")
        return
    stop, uncovered, wait_min = ww
    f = conditions(stop["lat"], stop["lng"], stop["start"])
    a, b = options_at(stop, wait_min)
    line(f"KEY MOMENT on Google's route: {stop['stop']}, {stop['start']:%-I:%M}–{stop['end']:%-I:%M %p} "
         f"({wait_min:.0f} min wait, {uncovered:.0f} min with nothing open within 100 m)")
    line(f"FACTS: {'dark' if f['dark'] else 'daylight'} (sunset {f['sunset']}) · {f['sky']} · rain {f['rain_pct']}% "
         f"({f['rain_mm']} mm) · {f['temp_c']} °C   [{f['source']}]")
    line(f"OPTION A: {a['title']} — outside {a['outside_min']} min. {a['detail']}")
    if b and b.get("skipped"):
        line(f"OPTION B: {b['title']} — {b['detail']}")
    elif b:
        line(f"OPTION B: {b['title']} — outside {b['outside_min']} min. {b['detail']} (open {b['closes_in_min']} more min)")
    else:
        line("OPTION B: none — no place within 250 m stays open for the whole wait.")
    pa = prompt_a(stop, f, wait_min)
    pb = prompt_b(stop, f, b) if b and not b.get('skipped') else None
    line(f"\nPAN 2 PROMPT A:\n  {pa}")
    if pb:
        line(f"PAN 2 PROMPT B:\n  {pb}")
    line(f"\nStarting frame: {NIGHT_FRAME} (stand-in photo of a nearby street, made night by PAN 2 earlier)")

    report = {"trip": {"origin": ORIGIN, "destination": DEST, "depart": DEPART.isoformat()},
              "routes": [route_json(r) for r in routes],
              "key_moment": {"stop": stop["stop"], "start": stop["start"].isoformat(), "wait_min": wait_min,
                             "uncovered_min": uncovered}, "facts": f, "option_a": a, "option_b": b,
              "prompts": {"A": pa, "B": pb}}

    if generate and pb:
        from wt.simulate import generate as gen, grab, check
        for name, prompt in (("A", pa), ("B", pb)):
            folder = OUT / f"option_{name}"
            line(f"\nGenerating option {name} …")
            res = gen(prompt, NIGHT_FRAME, 10, folder)
            fr = grab(folder / "output.mp4", folder)
            qs = {"night": "Is it night (dark sky, artificial light)?",
                  "same_street": "Is it recognisably the same street as the REFERENCE (same buildings and signs)?",
                  "continuous": "Do the frames look like one continuous shot with no jumps or morphing?"}
            if f["raining"]:
                qs["wet"] = "Is the ground wet or is rain visible?"
            if name == "A":
                qs["waiting"] = "Does the viewpoint stay roughly in one place on the street (waiting, not entering a building)?"
            else:
                qs["inside"] = "By the last frame, is the camera at or inside the entrance of a lit, open shop?"
            ch, _ = check(fr, qs, reference=NIGHT_FRAME)
            passed = sum(v.get("answer") == "yes" for v in ch.values())
            res["checks"], res["passed"] = ch, f"{passed}/{len(qs)}"
            report[f"clip_{name}"] = res
            line(f"  made in {res['seconds_to_make']} s · checks passed {passed}/{len(qs)} · spent so far ${res['usd_total']:.2f}")
            for k, v in ch.items():
                line(f"    {k}: {v.get('answer')} — {v.get('why')}")
    (OUT / "report.json").write_text(json.dumps(report, indent=1, default=str))
    line(f"\nReport: {OUT / 'report.json'}")


if __name__ == "__main__":
    main("--generate" in sys.argv)
