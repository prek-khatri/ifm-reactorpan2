"""Real conditions at a place and minute: weather and darkness (Open-Meteo, no key)."""
from .core import cached_get

WMO = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       80: "light showers", 81: "showers", 82: "heavy showers", 95: "thunderstorm"}


def conditions(lat, lng, when):
    day = when.strftime("%Y-%m-%d")
    w = cached_get("meteo", f"https://api.open-meteo.com/v1/forecast?latitude={lat:.3f}&longitude={lng:.3f}"
                   f"&hourly=temperature_2m,precipitation_probability,precipitation,weather_code,is_day"
                   f"&daily=sunset,sunrise&timezone=America/Los_Angeles&start_date={day}&end_date={day}")
    h = w["hourly"]
    i = h["time"].index(when.strftime("%Y-%m-%dT%H:00"))
    sunset = w["daily"]["sunset"][0][11:16]
    rain_mm, rain_pct = h["precipitation"][i], h["precipitation_probability"][i]
    sky = WMO.get(h["weather_code"][i], f"code {h['weather_code'][i]}")
    return {"source": "Open-Meteo forecast", "aqi": air_quality(lat, lng, when), "temp_c": h["temperature_2m"][i], "rain_pct": rain_pct,
            "rain_mm": rain_mm, "sky": sky, "dark": not h["is_day"][i], "sunset": sunset,
            "raining": rain_mm >= 0.1 or rain_pct >= 50}


def air_quality(lat, lng, when):
    """US AQI for that hour (Open-Meteo air-quality forecast, no key). None if unavailable: never breaks a trip."""
    day = when.strftime("%Y-%m-%d")
    try:
        a = cached_get("meteo", f"https://air-quality-api.open-meteo.com/v1/air-quality?latitude={lat:.3f}&longitude={lng:.3f}"
                       f"&hourly=us_aqi&timezone=America/Los_Angeles&start_date={day}&end_date={day}")
        h = a["hourly"]
        return h["us_aqi"][h["time"].index(when.strftime("%Y-%m-%dT%H:00"))]
    except Exception:
        return None
