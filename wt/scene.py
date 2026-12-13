"""Turn real facts about one minute of a route into a PAN 2 prompt.

Every sentence in the prompt comes from a fact we can cite (Open-Meteo, Google Places hours,
Google Routes). The 'because' list is shown next to the clip (glass box)."""
from datetime import timedelta
from .core import haversine
from .places import open_at, closes_after, week_minute

NEAR_M = 150


def nearby_status(lat, lng, when, places):
    """Open and closed places near a point at a minute, with when the closed ones closed."""
    open_, closed = [], []
    for pl in places:
        d = haversine(lat, lng, pl["lat"], pl["lng"])
        if d > NEAR_M:
            continue
        kind = (pl.get("type") or "shop").replace("_", " ")
        if open_at(pl, when):
            open_.append({"name": pl["name"], "type": kind, "m": round(d), "open_for_min": closes_after(pl, when)})
        else:
            # most recent close before `when`, same day only
            m = week_minute(when)
            ends = [c for o, c in pl["ranges"] if c <= m and m - c < 12 * 60]
            last = (when - timedelta(minutes=m - max(ends))).strftime("%-I:%M %p") if ends else None
            closed.append({"name": pl["name"], "type": kind, "m": round(d), "closed_at": last})
    return sorted(open_, key=lambda x: x["m"]), sorted(closed, key=lambda x: x["m"])


LIT = {"bright": "The area is brightly lit, lamps on all along it.",
       "dim": "Only a few lamps are on; much of it sits in shadow between pools of light.",
       "dark": "It is very dark; almost no lamps are on."}
SHELTER = {"covered": "A covered canopy stands overhead.", "seating only": "There are benches but no roof.",
           "none": "There is no roof and no bench."}


def wait_prompt(stop, when, f, open_, closed, has_photo, ci=None, night_photo=False):
    """ci: merged check-in answers {question: {"value", "at"}} for this spot and time of day.
    night_photo: the starting photo is a check-in taken around this time, so no time-lapse is needed."""
    ci = ci or {}
    because = [f"Open-Meteo: {'dark' if f['dark'] else 'daylight'} at {when:%-I:%M %p} (sunset {f['sunset']}), "
               f"{f['sky']}, {f['temp_c']:.0f} °C, rain {f['rain_pct']}%"]
    s = []
    if night_photo:
        s.append(f"This {stop} as it is at {when:%-I:%M %p}. Time passes slowly.")
        because.append("Start photo: a check-in photo taken here around this time of day")
    elif f["dark"] and has_photo:
        # Learned: "make this photo night" fails; a time-lapse into night works.
        s.append(f"Time-lapse of this {stop} from late afternoon into night.")
        s.append("The daylight fades and the sky turns dark.")
    elif f["dark"]:
        s.append(f"Night at {stop}, {when:%-I:%M %p}. It is dark.")
    else:
        s.append(f"{stop} in daylight at {when:%-I:%M %p}.")
    if f["dark"]:
        if "lit" in ci:
            s.append(LIT[ci["lit"]["value"]])
            because.append(f"Check-in: lighting '{ci['lit']['value']}'")
        elif not night_photo:
            s.append("The lamps switch on, casting pools of light.")
    if "shelter" in ci:
        s.append(SHELTER[ci["shelter"]["value"]])
        because.append(f"Check-in: shelter '{ci['shelter']['value']}'")
    if f["raining"]:
        s.append("Rain begins to fall and the ground turns wet and reflective.")
    else:
        s.append(f"It is a {f['sky']}, {'cold ' if f['temp_c'] < 12 else ''}evening; the ground is dry.")
    someone_saw_open = ci.get("open", {}).get("value") == "yes"
    if open_:
        o = open_[0]
        s.append(f"A lit {o['type']} about {o['m']} metres away is open, its windows glowing.")
        because.append(f"Google Places hours: {o['name']} ({o['type']}, {o['m']} m) open {o['open_for_min']} more min")
    elif someone_saw_open:
        s.append("One lit storefront nearby is still open.")
        because.append("Check-in says something is open; Google Places hours list nothing open within 150 m")
    else:
        names = ", ".join(c["name"] + (f" (closed {c['closed_at']})" if c["closed_at"] else "") for c in closed[:2])
        s.append("The nearby buildings go dark, their windows unlit; nothing nearby is open.")
        because.append("Google Places hours: nothing open within 150 m at this minute"
                       + (f"; closed: {names}" if names else "")
                       + ("; a check-in agrees" if ci.get("open", {}).get("value") == "no" else ""))
    s.append("Static camera at eye level, one continuous shot.")
    return " ".join(s), because


def street_of(lat, lng, places):
    """Street name from the nearest place's address (e.g. '440 N Pastoria Ave, Sunnyvale' -> 'N Pastoria Ave')."""
    near = sorted(places, key=lambda pl: haversine(lat, lng, pl["lat"], pl["lng"]))[:1]
    if near and near[0].get("address") and haversine(lat, lng, near[0]["lat"], near[0]["lng"]) < 200:
        first = near[0]["address"].split(",")[0].strip()
        parts = first.split(" ", 1)
        return parts[1] if len(parts) == 2 and parts[0][0].isdigit() else first
    return None


def walk_prompt(street, when, f, open_, closed, photo, ci=None, night_photo=False):
    """Someone walking along this street at this minute. Facts only."""
    ci = ci or {}
    where = street or "a suburban street"
    because = [f"Open-Meteo: {'dark' if f['dark'] else 'daylight'} at {when:%-I:%M %p} (sunset {f['sunset']}), "
               f"{f['sky']}, {f['temp_c']:.0f} °C, rain {f['rain_pct']}%",
               f"Google Routes: walking along {where} at {when:%-I:%M %p}"]
    s = []
    if photo and f["dark"] and not night_photo:
        s.append(f"Time-lapse of this street from late afternoon into night. The daylight fades and the sky turns dark.")
    elif photo:
        s.append(f"This street as it is at {when:%-I:%M %p}.")
    else:
        s.append(f"{'Night' if f['dark'] else 'Daytime'}, {when:%-I:%M %p}, walking along the sidewalk of {where}, a suburban street.")
    if f["dark"]:
        if "lit" in ci:
            s.append(LIT[ci["lit"]["value"]])
            because.append(f"Check-in: lighting '{ci['lit']['value']}'")
        else:
            s.append("Street lamps cast pools of light on the sidewalk.")
    s.append("Rain falls and the pavement is wet and reflective." if f["raining"]
             else f"It is a {f['sky']}, {'cold ' if f['temp_c'] < 12 else ''}night; the pavement is dry.")
    if open_:
        o = open_[0]
        s.append(f"Just ahead, a brightly lit {o['type']} is open, its lights and signs glowing.")
        because.append(f"Google Places hours: {o['name']} ({o['type']}, {o['m']} m) open {o['open_for_min']} more min")
    elif ci.get("open", {}).get("value") == "yes":
        s.append("One lit storefront ahead is still open.")
        because.append("Check-in says something is open; Google Places hours list nothing open within 150 m")
    else:
        names = ", ".join(c["name"] + (f" (closed {c['closed_at']})" if c["closed_at"] else "") for c in closed[:2])
        s.append("The buildings along the street are dark, their windows unlit; nothing nearby is open.")
        because.append("Google Places hours: nothing open within 150 m at this minute" + (f"; closed: {names}" if names else ""))
    s.append("Camera at eye level walking forward along the sidewalk, one continuous shot.")
    return " ".join(s), because


def ride_prompt(line, frm, to, when, f):
    because = [f"Google Routes: on {line} from {frm} toward {to} at {when:%-I:%M %p}",
               f"Open-Meteo: {'dark' if f['dark'] else 'daylight'} (sunset {f['sunset']}), {f['sky']}, {f['temp_c']:.0f} °C"]
    s = [f"{'Night' if f['dark'] else 'Daytime'}, {when:%-I:%M %p}, seen from a seated passenger inside a brightly lit city bus."
         " Warm interior lights."]
    s.append("Through the windows, " + ("rain streaks the glass and " if f["raining"] else "")
             + "street lights and shop signs of a suburban road slide past.")
    s.append("The bus drives steadily forward. Camera at seated eye level looking toward the front, one continuous shot.")
    return " ".join(s), because


def _night(when, f):
    """True when it's at least an hour after sunset: the time-lapse must end in full night, not dusk."""
    h, m = map(int, f["sunset"].split(":"))
    after = (when.hour * 60 + when.minute) - (h * 60 + m)
    if after < 0:
        after += 24 * 60          # after midnight (e.g. 12:25 AM) is still the same night
    return f["dark"] and after >= 60


def stop_prompt(stop, when, f, open_, ci=None, night_photo=False, bus_line=None, role="board", train=False):
    """A calm, factual preview of a bus or train stop at the minute you'll be there.
    Describes what is there (light, weather, what's open, the bus arriving); never adds mood or danger.
    Closed places are listed in the facts panel, not acted out in the video."""
    ci = ci or {}
    because = [f"Open-Meteo: {'after sunset' if f['dark'] else 'daylight'} at {when:%-I:%M %p} (sunset {f['sunset']}), "
               f"{f['sky']}, {f['temp_c']:.0f} °C, rain {f['rain_pct']}%",
               f"Google Routes: {'board' if role == 'board' else 'get off'} {bus_line or 'the bus'} at {stop}, {when:%-I:%M %p}"]
    place, vehicle = ("train station platform", "train") if train else ("bus stop", "city bus")
    s = []
    if night_photo:
        s.append(f"This {place} as it is in the evening, {when:%-I:%M %p}.")
        because.append("Start photo: a check-in photo taken here around this time of day")
    elif f["dark"]:
        # Learned: "make this photo night" keeps the daylight; a gentle time-lapse into evening works.
        s.append(f"Time-lapse of this {place} from late afternoon into night. The sky turns fully dark."
                 if _night(when, f) else f"Time-lapse of this {place} from late afternoon into evening. The sky gradually darkens.")
    else:
        s.append(f"This {place} at {when:%-I:%M %p}, in daylight.")
    if f["dark"]:
        if "lit" in ci:
            s.append({"bright": "The street lights and the stop are well lit.",
                      "dim": "A few street lights are on near the stop.",
                      "dark": "Only a little light reaches the stop."}[ci["lit"]["value"]])
            because.append(f"Check-in: lighting '{ci['lit']['value']}'")
        else:
            s.append("The street lights come on.")
    if "shelter" in ci:
        s.append({"covered": "The stop has a covered shelter.", "seating only": "The stop has a bench.",
                  "none": "The stop is a pole and a sign on the sidewalk."}[ci["shelter"]["value"]])
        because.append(f"Check-in: shelter '{ci['shelter']['value']}'")
    s.append("Light rain falls and the pavement is wet." if f["raining"]
             else f"The weather is {f['sky']} and the pavement is dry.")
    if open_:
        o = open_[0]
        s.append(f"A {o['type']} nearby is open, its windows lit.")
        because.append(f"Google Places hours: {o['name']} ({o['type']}, {o['m']} m) open until "
                       f"{(when + timedelta(minutes=o['open_for_min'])):%-I:%M %p}")
    # No arriving vehicle: we can't tell from the photo where the tracks or kerb are, and PAN 2 then
    # puts a bus on a train platform or a train in a plaza (see out/failures.jsonl). The stop itself is the point.
    s.append("Time passes calmly.")
    s.append("Static camera at eye level on the sidewalk, one continuous shot.")
    return " ".join(s), because


def street_prompt(street, when, f, open_, ci=None, night_photo=False):
    """A calm, factual preview of the street you'll walk, at the minute you'll be there."""
    ci = ci or {}
    because = [f"Open-Meteo: {'after sunset' if f['dark'] else 'daylight'} at {when:%-I:%M %p} (sunset {f['sunset']}), "
               f"{f['sky']}, {f['temp_c']:.0f} °C, rain {f['rain_pct']}%",
               f"Google Routes: walking along {street or 'this street'} at {when:%-I:%M %p}"]
    s = []
    if night_photo:
        s.append(f"This street as it is in the evening, {when:%-I:%M %p}.")
        because.append("Start photo: a check-in photo taken here around this time of day")
    elif f["dark"]:
        s.append("Time-lapse of this street from late afternoon into night. The sky turns fully dark."
                 if _night(when, f) else "Time-lapse of this street from late afternoon into evening. The sky gradually darkens.")
    else:
        s.append(f"This street at {when:%-I:%M %p}, in daylight.")
    if f["dark"]:
        if "lit" in ci:
            s.append({"bright": "The street lights are on all along the street.",
                      "dim": "A few street lights are on along the street.",
                      "dark": "Only a little light reaches the sidewalk."}[ci["lit"]["value"]])
            because.append(f"Check-in: lighting '{ci['lit']['value']}'")
        else:
            s.append("The street lights come on.")
    s.append("Light rain falls and the pavement is wet." if f["raining"]
             else f"The weather is {f['sky']} and the pavement is dry.")
    if open_:
        o = open_[0]
        s.append(f"A {o['type']} along the street is open, its windows lit.")
        because.append(f"Google Places hours: {o['name']} ({o['type']}, {o['m']} m) open until "
                       f"{(when + timedelta(minutes=o['open_for_min'])):%-I:%M %p}")
    s.append("Time passes calmly. Static camera at eye level on the sidewalk, looking along the street, one continuous shot.")
    return " ".join(s), because
