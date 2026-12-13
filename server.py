"""Local web page for one Stopwise run (plain test page, not the final UI).

  .venv/bin/python server.py      then open http://localhost:8030
"""
import base64, json, re, subprocess, sys, tempfile
from pathlib import Path
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
app = FastAPI()


class Trip(BaseModel):
    origin: str
    destination: str
    time: str
    mode: str = "transit"
    generate: bool = False
    make: str | None = None      # "pick:0" -> make just that one preview (~$0.04)
    force: bool = False          # re-plan even if this exact trip was planned before (used after a check-in)


class CheckIn(BaseModel):
    spot: str
    lit: str | None = None
    open: str | None = None
    shelter: str | None = None
    at: str | None = None
    photo_b64: str | None = None
    photo_name: str | None = None


@app.get("/")
def index():
    # local page only: the browser needs the Maps key to draw Google Maps (Maps JavaScript API)
    import os
    from wt import core  # loads .env
    return HTMLResponse((ROOT / "web" / "index.html").read_text().replace("__GMAPS_KEY__", os.environ.get("GOOGLE_MAPS_API_KEY", "")),
                        headers={"Cache-Control": "no-store"})   # always the latest page, never a stale copy


SAVED = ROOT / "out" / "saved_trips"


@app.post("/api/run")
def run(trip: Trip):
    # The same trip again shows the saved result: no Google or PAN 2 calls, no cost. Only Plan on a new trip,
    # or a check-in (force), runs the pipeline.
    import hashlib
    key = hashlib.sha256(json.dumps([trip.origin.strip().lower(), trip.destination.strip().lower(), trip.time, trip.mode]).encode()).hexdigest()[:16]
    saved = SAVED / f"{key}.json"
    if saved.exists() and not trip.force and not trip.make and not trip.generate:
        return {"ok": True, "log": "saved result (no new calls)", "report": json.loads(saved.read_text()), "saved": True}
    args = [f"--from={trip.origin}", f"--to={trip.destination}", f"--time={trip.time}", f"--mode={trip.mode}"]
    if trip.generate:
        args.append("--generate")
    if trip.make and re.fullmatch(r"(google|pick):\d+", trip.make):
        args.append(f"--make={trip.make}")
    p = subprocess.run([sys.executable, "run_case.py", *args], cwd=ROOT, capture_output=True, text=True, timeout=600)
    log = p.stdout + p.stderr
    m = re.search(r"^Report: (.+)$", log, re.M)
    report = json.loads((ROOT / m.group(1)).read_text()) if m and p.returncode == 0 else None
    if report is not None:
        SAVED.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(report))
    return {"ok": report is not None, "log": log, "report": report, "saved": False}


@app.post("/api/checkin")
def checkin(ci: CheckIn):
    args = [f"--spot={ci.spot}", "--demo"]
    for k in ("lit", "open", "shelter", "at"):
        v = getattr(ci, k)
        if v:
            args.append(f"--{k}={v}")
    photo_rel = None
    if ci.photo_b64:
        import uuid
        suffix = (Path(ci.photo_name or "photo.jpg").suffix or ".jpg").lower()
        if suffix not in (".jpg", ".jpeg", ".png", ".heic", ".webp"):
            suffix = ".jpg"
        keep = ROOT / "out" / "checkin_photos" / f"web_{uuid.uuid4().hex[:10]}{suffix}"
        keep.parent.mkdir(parents=True, exist_ok=True)
        keep.write_bytes(base64.b64decode(ci.photo_b64.split(",")[-1]))
        photo_rel = str(keep.relative_to(ROOT))
        args.append(f"--photo={keep}")
    p = subprocess.run([sys.executable, "checkin.py", *args], cwd=ROOT, capture_output=True, text=True)
    if p.returncode != 0:
        return {"ok": False, "log": p.stdout + p.stderr}
    # Add it to saved trips straight away, so the step shows it without re-planning (no new Google or PAN 2 calls).
    answers = {k: getattr(ci, k) for k in ("lit", "open", "shelter") if getattr(ci, k)}
    from datetime import datetime, timezone
    sent = datetime.now(timezone.utc).isoformat()
    for f in SAVED.glob("*.json") if SAVED.exists() else []:
        rep, changed = json.loads(f.read_text()), False
        day = rep["case"]["depart"][:10]
        for route in rep["routes"].values():
            for st in route["stretches"]:
                if st.get("where") == ci.spot:
                    ch = st.setdefault("checkins", {"count": 0, "answers": {}})
                    ch["count"] = ch.get("count", 0) + 1
                    for k, v in answers.items():
                        ch["answers"][k] = {"value": v, "at": f"{day}T{ci.at or '00:00'}:00-08:00", "demo": True,
                                            "sent": sent}   # when it was actually sent: the page shows "N min ago"
                    if photo_rel:
                        st["checkin_photo"] = photo_rel
                    changed = True
        if changed:
            f.write_text(json.dumps(rep))
    return {"ok": True, "answers": answers, "photo": photo_rel, "sent": sent, "log": p.stdout + p.stderr}


@app.post("/api/checkins/clear")
def clear_checkins():
    f = ROOT / "out" / "checkins.jsonl"
    if f.exists():
        f.rename(f.with_suffix(".jsonl.bak"))   # kept as a backup, not deleted
    return {"ok": True}


@app.get("/media")
def media(path: str):
    p = Path(path).resolve()
    if not any(p.is_relative_to(ROOT / d) for d in ("out", "cache")) or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8030)
