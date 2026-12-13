"""Waze-style check-ins: short factual answers (and an optional photo) from someone at a spot.

Questions are facts only: is it lit? is anything open? is there shelter or seating?
Expiry: 'lit' and 'open' answers last 7 days but only for the same time of day (within 90 min);
a photo counts as that time of day too. Stored in out/checkins.jsonl (one line each).

What a check-in changes:
  * alerts for the next person ("Checked in 12 min ago: platform dimly lit")
  * the PAN 2 preview: a night check-in photo replaces the daytime Google photo as the starting frame,
    and the answers go into the prompt (so the preview is corrected by people who were there)."""
import json, shutil
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from .core import ROOT

TZ = ZoneInfo("America/Los_Angeles")
STORE = ROOT / "out" / "checkins.jsonl"
PHOTOS = ROOT / "out" / "checkin_photos"
QUESTIONS = {"lit": ("Is it well lit here?", ["bright", "dim", "dark"]),
             "open": ("Is anything open within sight?", ["yes", "no"]),
             "shelter": ("Is there shelter or seating?", ["covered", "seating only", "none"])}
KEEP_DAYS, SAME_TIME_MIN = 7, 90


def add(spot, at, answers, photo=None, demo=False):
    rec = {"spot": spot, "at": at.isoformat(), "answers": answers, "photo": None, "demo": demo}
    if photo:
        PHOTOS.mkdir(parents=True, exist_ok=True)
        dst = PHOTOS / f"{spot.replace(' ', '_')}_{at:%Y%m%d_%H%M}{Path(photo).suffix}"
        shutil.copy(photo, dst)
        rec["photo"] = str(dst)
    STORE.parent.mkdir(exist_ok=True)
    with STORE.open("a") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def _tod_gap(a, b):
    d = abs((a.hour * 60 + a.minute) - (b.hour * 60 + b.minute))
    return min(d, 1440 - d)


def valid_for(spot, when):
    """Check-ins for this spot that still count at `when`, newest first."""
    if not STORE.exists():
        return []
    out = []
    for line in STORE.read_text().splitlines():
        r = json.loads(line)
        at = datetime.fromisoformat(r["at"])
        if r["spot"].lower() != spot.lower() or at > when:
            continue
        if when - at <= timedelta(days=KEEP_DAYS) and _tod_gap(at, when) <= SAME_TIME_MIN:
            out.append({**r, "_at": at})
    return sorted(out, key=lambda r: r["_at"], reverse=True)


def merged(spot, when):
    """Newest answer per question, plus the newest photo, with how old each is."""
    recs = valid_for(spot, when)
    ans, photo = {}, None
    for r in recs:
        for k, v in r["answers"].items():
            if k not in ans:
                ans[k] = {"value": v, "at": r["_at"], "demo": r["demo"]}
        if photo is None and r["photo"]:
            photo = {"path": r["photo"], "at": r["_at"], "demo": r["demo"]}
    return ans, photo, len(recs)


def ago(at, now):
    m = int((now - at).total_seconds() // 60)
    return f"{m} min ago" if m < 120 else f"{m // 60} h ago" if m < 2880 else f"{m // 1440} days ago"

LABEL = {"lit": "lighting", "open": "anything open:", "shelter": "shelter:"}
