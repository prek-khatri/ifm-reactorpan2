"""PAN 2 option previews: prompt from facts, hard spend cap, frame grabs, yes/no plausibility check."""
import base64, json, os, subprocess, threading, time
from pathlib import Path
import httpx
import imageio_ffmpeg
import pan2
from .core import ROOT

LEDGER = ROOT / "out" / "spend.json"
USD_PER_SEC = 0.004          # measured: 20 s of video cost $0.08
CAP_USD = 5.00
_LOCK = threading.Lock()       # previews are made in parallel: the cap check and the ledger must not race
_PENDING = {"usd": 0.0}       # money reserved by clips still being made
CHECK_MODELS = ["claude-haiku-5-5", "claude-haiku-4-5-20251001"]   # first one the key can use


def spent():
    if LEDGER.exists():
        return json.loads(LEDGER.read_text())
    return {"seconds": 20, "usd": 0.08, "clips": ["3 setup tests"]}  # the 3 test clips made earlier


def clip_folder(prompt, start_image, seconds, seed):
    """Same prompt + photo + seed + length -> same folder, so re-runs reuse the clip for free."""
    import hashlib
    h = hashlib.sha256(json.dumps([prompt, seconds, seed]).encode())
    if start_image:
        h.update(Path(start_image).read_bytes())
    return ROOT / "out" / "clips" / h.hexdigest()[:16]


def generate(prompt, start_image, seconds, folder=None, seed=1000):
    folder = folder or clip_folder(prompt, start_image, seconds, seed)
    if (Path(folder) / "output.mp4").exists():
        meta = json.loads((Path(folder) / "meta.json").read_text())
        return {**meta, "reused": True, "usd_total": spent()["usd"]}
    cost = seconds * USD_PER_SEC
    with _LOCK:
        led = spent()
        if led["usd"] + _PENDING["usd"] + cost > CAP_USD:
            raise RuntimeError(f"Spend cap: ${led['usd']:.2f} spent, this clip would pass ${CAP_USD:.2f}")
        _PENDING["usd"] += cost
    try:
        key = pan2.load_env()
        fid = pan2.upload(key, start_image) if start_image else None
        g, took = pan2.generate(key, prompt, seconds, fid, seed)
        pan2.download(g, folder)
    except SystemExit as e:              # pan2.py exits on API errors; turn that into a normal error
        raise RuntimeError(str(e))
    finally:
        with _LOCK:
            _PENDING["usd"] -= cost
    with _LOCK:
        led = spent()
        led["seconds"] += seconds
        led["usd"] = round(led["usd"] + cost, 4)
        led["clips"].append(str(folder))
        LEDGER.parent.mkdir(exist_ok=True)
        LEDGER.write_text(json.dumps(led, indent=1))
    caption = None
    rj = Path(folder) / "result.json"
    if rj.exists():
        for m in json.loads(rj.read_text()).get("messages", []):
            if m.get("type") == "clip_generated":
                caption = m["data"]["clip"].get("caption")
    meta = {"folder": str(folder), "seconds_to_make": round(took), "seed": seed, "seconds": seconds,
            "caption": caption, "prompt": prompt, "start_image": str(start_image) if start_image else None,
            "usd": round(cost, 4)}
    (Path(folder) / "meta.json").write_text(json.dumps(meta, indent=1))
    return {**meta, "reused": False, "usd_total": led["usd"]}


def grab(video, folder, fractions=(0.1, 0.5, 0.95)):
    """Extract frames at fractions of the clip length."""
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    probe = subprocess.run([ff, "-i", str(video)], capture_output=True, text=True).stderr
    dur = 5.0
    for line in probe.splitlines():
        if "Duration:" in line:
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            dur = int(h) * 3600 + int(m) * 60 + float(s)
    paths = []
    for f in fractions:
        p = Path(folder) / f"frame_{int(f * 100):02d}.jpg"
        subprocess.run([ff, "-loglevel", "error", "-y", "-ss", f"{dur * f:.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", "scale=624:-1", str(p)], check=True)
        paths.append(p)
    return paths


def check(frame_paths, questions, reference=None):
    """Ask a vision model yes/no questions about the clip. Code, not the model, decides pass/fail."""
    content = []
    if reference:
        content += [{"type": "text", "text": "REFERENCE: the real photo the clip started from."},
                    _img(reference)]
    for i, p in enumerate(frame_paths):
        content += [{"type": "text", "text": f"CLIP FRAME {i + 1} of {len(frame_paths)} (in time order)."}, _img(p)]
    qs = "\n".join(f"{k}: {q}" for k, q in questions.items())
    content.append({"type": "text", "text":
        "Answer each question about the CLIP FRAMES with yes or no, judging only what is visible. "
        "Reply with JSON only: {\"<id>\": {\"answer\": \"yes\"|\"no\", \"why\": \"<10 words>\"}}.\n" + qs})
    for model in CHECK_MODELS:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
            "content-type": "application/json"},
            json={"model": model, "max_tokens": 800, "messages": [{"role": "user", "content": content}]})
        if r.status_code != 404:
            break
    r.raise_for_status()
    txt = next(b["text"] for b in r.json()["content"] if b.get("type") == "text")
    txt = txt[txt.find("{"): txt.rfind("}") + 1]
    return json.loads(txt), model


def _img(p):
    data = base64.b64encode(Path(p).read_bytes()).decode()
    mt = "image/png" if str(p).endswith(".png") else "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": mt, "data": data}}
