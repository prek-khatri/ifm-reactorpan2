# Stopwise

**Smarter stops, better waits.**

Stopwise is a trip planner for when you're getting around on your own, especially after dark. Like Google Maps, it plans a transit route. Unlike Google Maps, it counts the **minutes you'll spend outside with nothing open nearby**, picks the route that keeps that number lowest, and uses **PAN 2** (IFM's world model, via FastPAN2 on Reactor) to show each walk and bus stop **at the time you'll actually be there**.

It's a planning app, not a safety app. It never calls a street "safe". It shows what can be known before you leave: what's open, how long you'll stand at a stop, the weather, and what the place looks like at that hour. The decision stays with you.

Built solo by **Preksha Premesh Khatri** at the IFM PAN 2 World Model Build Day (San Francisco, Dec 13, 2026). It's an extension of **[Stride](https://github.com/prek-khatri/search-hacks)**, my earlier SearchHack project (see [Built on Stride](#built-on-stride)).

<p align="center">
  <img src="docs/images/landing.png" width="200" alt="Stopwise landing screen">
  <img src="docs/images/plan.png" width="200" alt="Plan a trip, with recent trips">
  <img src="docs/images/compare.png" width="260" alt="Google's pick vs Stopwise, with the map">
  <img src="docs/images/step.png" width="260" alt="A walk at 7:15 PM, shown by PAN 2, with street lights and check-ins">
</p>
<p align="center"><sub>Open Stopwise · Plan a trip · Google vs Stopwise · Each stop at your time</sub></p>

**On two real trips, Stopwise cut the time outside with nothing open by 85%:** Sunnyvale 9.9 → 1.5 min, and downtown San Francisco 4.7 → 0.7 min while arriving a minute sooner.

---

## Built on Stride

Stopwise is an extension of **[Stride](https://github.com/prek-khatri/search-hacks)** ("Know your route. Take it in stride."), which I built at SearchHack (Telem AI) in Sunnyvale on Nov 14, 2026. Stride showed Google's fastest route next to one that keeps you near open businesses while you walk and wait.

Stopwise keeps that core idea and the rule for which routes can compete (leave within 10 minutes of Google's, fewer minutes outside with nothing open), and adds:

| New in Stopwise | What it does |
|---|---|
| **PAN 2 previews** | Each walk and stop shown at the time you'll be there, rolled forward from the real Street View photo |
| **Time-lapse** | Watch the real daytime photo turn into your time, so you recognise the place |
| **Google Places, minute by minute** | Checks what's open within 100 m at the exact minute you're there |
| **Street lights per stop** | Counted in real Street View photos and shown on every walk and stop |
| **Check-ins** | Anyone at a stop can report lighting, what's open or shelter for the next person |
| **Walking option** | The same trip on foot, with its time and (for shorter walks) its minutes outside with nothing open, to compare |
| **App prototype** | Landing, plan and trip screens, with recent trips and light/dark mode |

## What you see

The app has three screens: a landing page, **Plan a trip** (From, To, date, time, plus **Recent trips**) and **Your trip**. On the trip screen:

1. **A map first**, with the selected route bold and A/B pins. Tap A or B to zoom to street level; "Whole route" zooms back out.
2. **Conditions.** Day, sky, temperature, air quality (US AQI), and whether it's dark and when sunset is, from Open-Meteo.
3. **Two cards: Google vs Stopwise.** Google's pick (blue, dashed on the map) and Stopwise's pick (violet), each with *minutes outside with nothing open* in large type, trip time and legs. Tap a card to switch views.
4. **Your route, step by step.** Walk → board → ride → get off → walk → arrive. Each walk and stop row says whether something is open nearby (for example "Mel's Drive-In, open until 11:00 PM, 1 min walk") and about how many **street lights** are there, counted from Street View photos. Tap a row to open:
   - **the PAN 2 image of that spot at your time** (the default),
   - **▶ Time-lapse**: the clip PAN 2 made, from the real photo into your time,
   - **Real photo**: the Street View or Google Maps photo it started from,
   - **Check in here**: one tap each for lighting, open and shelter, plus a photo. It shows on the step right away ("Checked in 5 min ago").
5. **Other good options.** Runner-up routes that also pass the rule, and **Walk instead**. Selecting one redraws the map and swaps "Your route" to that option.
6. **Google's options.** Google's own route list, shown plain, with no PAN 2.

Nothing runs until you press **Show my stops**, and a trip planned before loads from its saved copy, so a refresh never spends money. Light and dark mode follow your phone, with a toggle in the top bar.

## How Stopwise picks a route

1. **Get routes.** The Google Routes API runs Google's normal transit search plus bus-only, train-only and rail-only searches, then removes duplicates (12 routes in our test cases).
2. **Check every minute.** Each minute you'd be walking or waiting becomes a point with a time. Google Places (New) is asked what's within 100 m and **open at that minute**. Event venues and similar places don't count, since you can't step into them.
3. **Who competes (Stride's rule).** A route must leave within **10 minutes** of Google's route and have **fewer minutes outside with nothing open** than Google's.
4. **Best balance wins.** Among those, the lowest score wins: minutes with nothing open, plus 1 point for every 5 minutes of extra trip time.

## How PAN 2 is used

Every photo of a place online is taken in daylight, but you might arrive at 7 PM in December. PAN 2 rolls the real photo forward to your time.

<p align="center">
  <img src="docs/images/real_photo.jpg" width="380" alt="Street View photo of W Maude Ave, Sunnyvale, in daylight">
  <img src="docs/images/pan2_715pm.jpg" width="380" alt="PAN 2 image of the same street at 7:15 PM">
</p>
<p align="center"><sub><b>Left:</b> the real Street View photo of W Maude Ave, Sunnyvale (2022). <b>Right:</b> PAN 2, the same street at 7:15 PM on Dec 13. Imagery © Google.</sub></p>

For each walk, stop and get-off point on the recommended route:

1. **Start from a real photo.** A recent check-in photo if there is one, otherwise Google Street View facing along the street, or a Google Maps photo of the stop.
2. **Prompt only with facts.** The prompt is built from verified facts only: time, sunset, weather, what's open. It always uses the time-lapse form ("Time-lapse of this street from late afternoon into night. The sky turns fully dark…"), because we found a plain "make it night" keeps the daylight.
3. **Generate.** FastPAN2 on Reactor makes a 10 s clip (about 4¢). The last frame is the image shown at your time.
4. **Check.** Claude Haiku answers yes/no questions about the frames: night or day as expected, dry or wet as forecast, same place, no impossible vehicles. **Code decides pass or fail.** Misses found by a person are logged in `out/failures.jsonl`.

Every image is labelled **"simulated"**. Each step has a **"How was this made?"** panel listing the photo source, the exact prompt and the facts used.

## Test cases (saved, load instantly)

| Trip | Leave | Google's pick | Stopwise's pick |
|---|---|---|---|
| 880 W Maude Ave, Sunnyvale → Santa Clara University | 7:00 PM | Bus 21 → Caltrain, 26 min, **9.9 min** outside with nothing open | Bus 21 straight through, 41 min, **1.5 min** |
| Salesforce Tower → Macy's Union Square, SF | 9:00 PM | Bus 5, 12 min, **4.7 min** | Bus 14R, 11 min, **0.7 min** |
| Salesforce Tower → Macy's Union Square, SF | 9:00 AM (Mon) | Bus 38R, 13 min, **1.8 min** | Bus 14R, 12 min, **0 min** |

PAN 2 spend for everything built and tested today: **$1.80**.

## What we tried and dropped

- **Ranking routes by street lights.** Claude counts lamps in two Street View photos of each walk and stop, and the app shows that count on each step as a rough guide ("About 2 street lights · in Street View photos"). But the same spot read 0 or 2 depending on which way the photo faced, and one photo read 2, 4 and 3 on three runs, so the counts **don't affect which route is picked** (`LIGHT_PTS = 0`). Check-ins and the PAN 2 night image fill in the rest.
- **OpenStreetMap street lamps.** There were zero lamps mapped on our Sunnyvale route, and the public servers were overloaded.
- **Asking PAN 2 for an arriving bus.** It drove a bus onto a train platform and parked a train in a plaza. Prompts no longer ask for vehicles.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# .env (never committed):
#   GOOGLE_MAPS_API_KEY=...   Routes API, Places API (New), Street View Static API, Maps JavaScript API
#   REACTOR_API_KEY=...       FastPAN2 on Reactor
#   ANTHROPIC_API_KEY=...     Claude Haiku, for the image checks
.venv/bin/python server.py            # then open http://localhost:8030 and press Plan
```

Command line (no web page): `.venv/bin/python run_case.py --from="..." --to="..." --time=21:00 [--no-previews]`

**Cost guards:**
- PAN 2 spend is capped at **$5** in `out/spend.json`.
- Paid Google Places searches are capped at 30 per run, and Street View lookups at 40 per run.
- Every response is cached, so re-planning the same trip is free.

## Code map

| File | What it does |
|---|---|
| `server.py` | FastAPI: the page, `/api/run` (plan or load a saved trip), `/api/checkin`, `/media` (serves only `out/` and `cache/`) |
| `run_case.py` | The pipeline: routes → open places → pick → steps → photos → PAN 2 → checks → report |
| `wt/routes.py`, `wt/plan.py` | Google Routes, sampling each minute, minutes outside, Stride's rule |
| `wt/places.py` | Google Places (New): what's open within 100 m at a given minute |
| `wt/photo.py` | Street View and Google Maps photos |
| `wt/scene.py` | Prompts built only from facts, with the "because" list shown in the app |
| `wt/simulate.py`, `pan2.py` | FastPAN2 on Reactor (upload, generate, poll), spend ledger, Claude Haiku checks |
| `wt/facts.py` | Open-Meteo weather, sunset and air quality |
| `wt/checkin.py`, `checkin.py` | Check-ins: lighting, open, shelter and a photo. Valid for 7 days at the same time of day |
| `wt/lights.py` | Street-light counting from Street View photos (shown per step, not used in scoring) |
| `web/index.html` | The whole web app: landing, plan and trip screens, Google Maps JS, light and dark mode, accessible (labels, 44 px targets, keyboard focus) |

## Credits

Stride (SearchHack, Nov 2026) for the route-comparison idea. PAN 2 by IFM, served by Reactor. Google Maps Platform (map and Street View imagery © Google), Open-Meteo, Claude (Anthropic).
