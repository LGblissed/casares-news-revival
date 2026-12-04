"""Fetch and normalize one shared, non-commercial Open-Meteo forecast."""

from datetime import date, datetime, timedelta
import json
import math
import time
from urllib.parse import urlencode

from edition import CASARES, UTC, SourceError


CURRENT = {"temperature_2m": "temperature", "weather_code": "code", "is_day": "isDay"}
DAILY = {
    "weather_code": "code", "temperature_2m_max": "max", "temperature_2m_min": "min",
    "precipitation_probability_max": "rain", "wind_speed_10m_max": "wind",
    "wind_gusts_10m_max": "gusts", "uv_index_max": "uv",
}
CODES = {0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77,
         80, 81, 82, 85, 86, 95, 96, 99}
BOUNDS = {
    "temperature": (-60, 65), "max": (-60, 65), "min": (-60, 65), "rain": (0, 100),
    "wind": (0, 350), "gusts": (0, 450), "uv": (0, 30),
}
URL = "https://api.open-meteo.com/v1/forecast?" + urlencode({
    "latitude": -35.624, "longitude": -61.365, "current": ",".join(CURRENT), "daily": ",".join(DAILY),
    "temperature_unit": "celsius", "wind_speed_unit": "kmh", "precipitation_unit": "mm",
    "timezone": "America/Argentina/Buenos_Aires", "forecast_days": 5,
})


def field(name, value):
    if value is None and name not in {"temperature", "code", "isDay"}:
        return None
    if name == "code":
        if type(value) is int and value in CODES:
            return value
    elif name == "isDay":
        if type(value) is int and value in {0, 1}:
            return bool(value)
    elif type(value) in {int, float} and math.isfinite(value) and BOUNDS[name][0] <= value <= BOUNDS[name][1]:
        return value
    raise ValueError(f"invalid forecast field {name}")


def normalize(payload, now):
    if payload["utc_offset_seconds"] != -10800:
        raise ValueError("non-Argentine forecast time")
    units = payload["daily_units"]
    if (payload["current_units"]["temperature_2m"] != "°C"
            or any(units[name] != unit for name, unit in
                   {"temperature_2m_max": "°C", "temperature_2m_min": "°C",
                    "precipitation_probability_max": "%", "wind_speed_10m_max": "km/h",
                    "wind_gusts_10m_max": "km/h"}.items())):
        raise ValueError("unexpected forecast units")
    current = payload["current"]
    observed = datetime.fromisoformat(current["time"])
    if observed.tzinfo is not None:
        raise ValueError("unexpected offset on local observation time")
    observed = observed.replace(tzinfo=CASARES)
    if not now - timedelta(hours=2) <= observed <= now + timedelta(minutes=30):
        raise ValueError("provider returned stale or future conditions")
    days = payload["daily"]
    today = now.astimezone(CASARES).date()
    if len(days["time"]) != 5:
        raise ValueError("expected five days")
    result = []
    for index, day in enumerate(days["time"]):
        if date.fromisoformat(day) != today + timedelta(days=index):
            raise ValueError("forecast days are not consecutive")
        row = {"date": day, **{name: field(name, days[key][index]) for key, name in DAILY.items()}}
        if row["max"] is not None and row["min"] is not None and row["min"] > row["max"]:
            raise ValueError("inverted temperature range")
        result.append(row)
    return {
        "version": 1, "observedAt": observed.astimezone(UTC).isoformat(timespec="seconds"),
        "current": {name: field(name, current[key]) for key, name in CURRENT.items()}, "days": result,
    }


def refresh_weather(saved, now, request):
    slot = int(now.timestamp()) // 1800
    if saved.get("slot") == slot:
        return saved
    start = time.monotonic()
    try:
        status, _, body = request(URL, headers={"Accept": "application/json"}, limit=64_000)
        if status != 200:
            raise SourceError(f"weather HTTP {status}")
        forecast = normalize(json.loads(body), now)
        print(json.dumps({"source": "weather", "status": "ok", "requests": 1, "bytes": len(body),
                          "seconds": round(time.monotonic() - start, 3), "observedAt": forecast["observedAt"]}))
        return {"slot": slot, "data": forecast, "failures": 0, "lastSuccess": now.isoformat(timespec="seconds")}
    except (SourceError, ValueError, TypeError, KeyError, IndexError, OverflowError, AttributeError) as error:
        print(f"Weather fetch retained prior snapshot: {type(error).__name__}")
        return {**saved, "slot": slot, "failures": saved.get("failures", 0) + 1}
