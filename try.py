"""Type a trip in and watch Stopwise run it (no UI).

  .venv/bin/python try.py
Press Enter at any question to keep the default (tonight's Sunnyvale -> Santa Clara University test case)."""
import subprocess, sys

D = {"from": "880 W Maude Ave, Sunnyvale, CA 94085", "to": "Santa Clara University, Santa Clara, CA", "time": "19:00"}
args = []
for k, q in (("from", "From"), ("to", "To"), ("time", "Leave at, today, 24h HH:MM")):
    v = input(f"{q} [{D[k]}]: ").strip() or D[k]
    args.append(f"--{k}={v}")
if input("Make the PAN 2 clips too? about $0.08, y/N: ").strip().lower() == "y":
    args.append("--generate")
subprocess.run([sys.executable, "run_case.py", *args])

while input("\nAdd a check-in at a spot and re-run? y/N: ").strip().lower() == "y":
    spot = input("  Spot (stop name as shown above, e.g. Sunnyvale): ").strip()
    ci = [f"--spot={spot}"]
    for k, q, opts in (("lit", "Is it well lit here?", "bright/dim/dark"), ("open", "Is anything open within sight?", "yes/no"),
                       ("shelter", "Is there shelter or seating?", "covered/seating only/none")):
        v = input(f"  {q} ({opts}, Enter to skip): ").strip()
        if v:
            ci.append(f"--{k}={v}")
    ph = input("  Photo path (optional, Enter to skip): ").strip()
    if ph:
        ci.append(f"--photo={ph}")
    at = input("  Time of the check-in HH:MM (Enter = now): ").strip()
    if at:
        ci.append(f"--at={at}")
    subprocess.run([sys.executable, "checkin.py", *ci])
    subprocess.run([sys.executable, "run_case.py", *args])
