"""Add a check-in for a spot (what a rider would tap in the app).

  .venv/bin/python checkin.py --spot=Sunnyvale --lit=dim --open=no --shelter=covered [--photo=night.jpg] [--at=19:20] [--demo]

--spot is the stop name as the route shows it (e.g. "Sunnyvale" for the Caltrain stop).
--at=HH:MM sets the time today (default now). --demo marks it as a demo check-in in every output.
Then re-run run_case.py: the alerts list it, and the preview prompt (and starting photo) change."""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
from wt import checkin

args = dict(a[2:].split("=", 1) if "=" in a else (a[2:], True) for a in sys.argv[1:] if a.startswith("--"))
if "spot" not in args:
    sys.exit(__doc__)
now = datetime.now(ZoneInfo("America/Los_Angeles"))
at = now.replace(hour=int(args["at"].split(":")[0]), minute=int(args["at"].split(":")[1]), second=0, microsecond=0) \
    if "at" in args else now
answers = {}
for k, (_, opts) in checkin.QUESTIONS.items():
    if k in args:
        if args[k] not in opts:
            sys.exit(f"--{k} must be one of {opts}")
        answers[k] = args[k]
rec = checkin.add(args["spot"], at, answers, args.get("photo"), demo=bool(args.get("demo")))
print("saved:", rec)
