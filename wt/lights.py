"""Street lights at each walking and standing step, counted in real Street View photos (two directions).

PAN 2 images are never used for this: they are simulated and can invent lights. The count is what a real
(daytime) photo shows, so it says how many lamps are there, not whether each one works tonight.
"""
import hashlib, json, os
from pathlib import Path
import httpx
from .core import CACHE
from .photo import street_view
from .plan import bearing
from .simulate import CHECK_MODELS, _img

LIGHTS = CACHE / "lights"
ASK = ("These are real street photos taken from ONE spot, looking in different directions. Count the distinct street "
       "lights you can see across them (lamp heads on poles, or lights mounted on buildings that light the sidewalk). "
       "Do not count traffic signals, signs, car lights or lit shop windows, and don't count the same lamp twice. "
       'Reply with JSON only: {"street_lights": <int>, "shop_lighting": "none"|"some"|"lots", "why": "<12 words>"}')


def _walk_coords(route):
    return [c for s in route["segments"] if s["kind"] == "walk" for c in s["coords"]]


def _heading(route, lat, lng):
    """The way the street runs at this spot: from the route's walking line nearest to it (None if no walk nearby)."""
    cs = _walk_coords(route)
    if len(cs) < 2:
        return None
    k = min(range(len(cs)), key=lambda j: (cs[j][0] - lat) ** 2 + (cs[j][1] - lng) ** 2)
    if (cs[k][0] - lat) ** 2 + (cs[k][1] - lng) ** 2 > 0.0006 ** 2:   # nearest walk point more than ~60 m away
        return None
    return bearing(cs[max(k - 1, 0)], cs[min(k + 1, len(cs) - 1)])


def count(lat, lng, heading):
    """Count street lights at a spot from two real photos (facing both ways along the street). Cached per spot."""
    hs = [heading, (heading + 180) % 360] if heading is not None else [0, 180]
    photos = [p for p in (street_view(lat, lng, h) for h in hs) if p]
    if not photos:
        return None
    key = hashlib.sha256(json.dumps([p["path"] for p in photos]).encode()).hexdigest()[:20]
    f = LIGHTS / f"{key}.json"
    if f.exists():
        return json.loads(f.read_text())
    content = [_img(p["path"]) for p in photos] + [{"type": "text", "text": ASK}]
    for model in CHECK_MODELS:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=90, headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={"model": model, "max_tokens": 1500, "messages": [{"role": "user", "content": content}]})
        if r.status_code != 404:
            break
    r.raise_for_status()
    txt = next(b["text"] for b in r.json()["content"] if b.get("type") == "text")
    out = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
    out.update(source=f"Counted in {len(photos)} Street View photos ({photos[0]['source'].split(', ')[-1]})", model=model)
    LIGHTS.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


def _steps(route):
    """Walking and standing spots: the route's own steps if it has them, else one per walk, wait and stop."""
    if route.get("stretches"):
        return route["stretches"]
    out = []
    for i, s in enumerate(route["segments"]):
        if s["kind"] == "walk" and s["minutes"] >= 1 and s["coords"]:
            c = s["coords"][len(s["coords"]) // 2]
            out.append({"kind": "walk", "time": s["start"], "lat": c[0], "lng": c[1], "label": f"Walk {s['minutes']} min"})
        elif s["kind"] == "wait" and s["coords"]:
            out.append({"kind": "wait", "time": s["start"], "lat": s["coords"][0][0], "lng": s["coords"][0][1], "label": f"Wait at {s['stop']}"})
        elif s["kind"] == "ride" and s["coords"]:
            if not (i and route["segments"][i - 1]["kind"] == "wait"):
                out.append({"kind": "board", "time": s["start"], "lat": s["coords"][0][0], "lng": s["coords"][0][1], "label": f"Board at {s['from']}"})
            out.append({"kind": "alight", "time": s["end"], "lat": s["coords"][-1][0], "lng": s["coords"][-1][1], "label": f"Get off at {s['to']}"})
    return out


def add_lights(route, spots=None):
    """Attach a light count to every walking/standing step and a total to the route. Never breaks a trip.
    `spots` (optional): the planner's own steps (a walk split by street), each with lat, lng, kind, label, time, heading."""
    total, seen, steps = 0, 0, []
    for s in spots or _steps(route):
        try:
            c = count(s["lat"], s["lng"], s["heading"] if "heading" in s else _heading(route, s["lat"], s["lng"]))
        except Exception as e:
            c = {"error": str(e)[:120]}
        if route.get("stretches"):
            s["lights"] = c
        if c and "street_lights" in c:
            total += c["street_lights"]; seen += 1
        steps.append({"label": s["label"], "time": s["time"], **(c or {})})
    route["lights"] = {"total": total, "spots": len(steps), "counted": seen, "steps": steps}
    return route["lights"]
