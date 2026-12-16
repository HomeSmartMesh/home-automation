import json
import logging
import math
import threading
from datetime import datetime, time
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class OutdoorWeather:
    """Poll model-based local conditions without blocking API requests."""

    @classmethod
    def configured(cls, location, publish):
        if not location:
            return None
        try:
            latitude, longitude = map(float, location.split(","))
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise ValueError
        except ValueError:
            logging.warning("Outdoor weather location must contain a latitude and longitude")
            return None
        return cls(latitude, longitude, publish)

    def __init__(self, latitude, longitude, publish):
        query = urlencode({
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,relative_humidity_2m,weather_code,is_day",
            "daily": "sunset",
            "timezone": "auto",
            "timeformat": "unixtime",
            "forecast_days": 1,
        })
        self.url = "https://api.open-meteo.com/v1/forecast?" + query
        self.publish = publish
        self.coordinates = f"{latitude},{longitude}"
        self.astronomy_key = None
        self.astronomy = {}
        self.stopped = threading.Event()
        self.worker = threading.Thread(target=self.run, name="outdoor-weather", daemon=True)

    def start(self):
        self.worker.start()

    def stop(self):
        self.stopped.set()
        self.worker.join(timeout=6)

    def run(self):
        while not self.stopped.is_set():
            try:
                with urlopen(self.url, timeout=5) as response:
                    weather = parse_weather(json.load(response))
                self.publish({**weather, **self.astronomy_for(weather["zone"])})
                interval = 900
            except (OSError, ValueError, TypeError, KeyError, ZoneInfoNotFoundError) as error:
                logging.warning("Outdoor weather refresh failed (%s)", type(error).__name__)
                interval = 300
            self.stopped.wait(interval)


    def astronomy_for(self, zone_name):
        zone = ZoneInfo(zone_name)
        day = datetime.now(zone).date()
        key = (day, zone_name)
        if key == self.astronomy_key:
            return self.astronomy
        offset = datetime.combine(day, time(12), zone).utcoffset().total_seconds() / 3600
        query = urlencode({"date": day.isoformat(), "coords": self.coordinates, "tz": offset})
        try:
            with urlopen("https://aa.usno.navy.mil/api/rstt/oneday?" + query, timeout=5) as reply:
                astronomy = parse_astronomy(json.load(reply), day, zone)
        except (OSError, ValueError, TypeError, KeyError) as error:
            logging.warning("Outdoor astronomy refresh failed (%s)", type(error).__name__)
            return {}
        self.astronomy_key = key
        self.astronomy = astronomy
        return astronomy


def parse_astronomy(response, day, zone):
    data = response["properties"]["data"]
    if (data["year"], data["month"], data["day"]) != (day.year, day.month, day.day):
        raise ValueError("Astronomy response date mismatch")

    result = {}
    events = {}
    for entry in data.get("sundata") or ():
        text = entry.get("time")
        if text:
            events[entry["phen"]] = int(datetime.combine(day, time.fromisoformat(text), zone).timestamp())
    dawn = events.get("Begin Civil Twilight")
    sunrise = events.get("Rise")
    sunset = events.get("Set")
    dusk_ends = events.get("End Civil Twilight")
    if None not in (dawn, sunrise, sunset, dusk_ends) and dawn < sunrise < sunset < dusk_ends:
        result["twilight"] = {"dawnAt": dawn, "sunriseAt": sunrise, "duskEndsAt": dusk_ends}
        result["sunsetAt"] = sunset

    phase = (data.get("curphase") or "").lower()
    fraction = (data.get("fracillum") or "").removesuffix("%")
    if fraction.isdecimal() and 0 <= int(fraction) <= 100:
        if phase in ("new moon", "full moon"):
            percent = 100 if phase == "full moon" else 0
        else:
            percent = int(fraction)
        result["moonPhase"] = {
            "illuminatedPct": percent,
            "waxing": phase.startswith("waxing") or phase == "first quarter",
            "date": day.isoformat(),
        }
    return result


def parse_weather(response):
    current = response["current"]
    temperature = current["temperature_2m"]
    humidity = current["relative_humidity_2m"]
    weather_code = current["weather_code"]
    day = current["is_day"]
    observed_at = current["time"]
    zone = response["timezone"]
    ZoneInfo(zone)
    if (type(temperature) not in (int, float) or not math.isfinite(temperature)
            or type(humidity) not in (int, float) or not 0 <= humidity <= 100
            or type(weather_code) is not int or weather_code < 0
            or type(day) is not int or day not in (0, 1)
            or type(observed_at) is not int or observed_at <= 0):
        raise ValueError("Invalid outdoor weather reading")
    sunset = next(iter(response.get("daily", {}).get("sunset") or []), None)
    return {
        "temperatureC": temperature,
        "humidityPct": round(humidity),
        "weatherCode": weather_code,
        "daylight": day == 1,
        "observedAt": observed_at,
        "sunsetAt": sunset if type(sunset) is int and sunset > 0 else None,
        "zone": zone,
    }
