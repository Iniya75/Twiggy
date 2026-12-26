"""Small cached Open-Meteo current-conditions client for contextual suggestions."""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import httpx

CITY_TIMEZONES = {
    'Bengaluru': 'Asia/Kolkata', 'Mumbai': 'Asia/Kolkata', 'Delhi': 'Asia/Kolkata',
    'Hyderabad': 'Asia/Kolkata', 'Chennai': 'Asia/Kolkata', 'Pune': 'Asia/Kolkata',
}

_cache: dict[tuple[float, float, str], tuple[float, dict]] = {}
_cache_lock = threading.RLock()


def local_time(city: str, now: datetime | None = None) -> datetime:
    """Return the current instant in the configured delivery city's IANA zone."""
    zone = ZoneInfo(CITY_TIMEZONES.get(city, 'Asia/Kolkata'))
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(zone)


def daypart(city: str, now: datetime | None = None) -> str:
    hour = local_time(city, now).hour
    if 5 <= hour < 12:
        return 'morning'
    if 12 <= hour < 17:
        return 'afternoon'
    if 17 <= hour < 21:
        return 'evening'
    return 'night'


def clear_weather_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _condition(current: dict) -> str:
    code = int(current.get('weather_code', -1))
    rain = float(current.get('rain') or 0) + float(current.get('showers') or 0)
    precipitation = float(current.get('precipitation') or 0)
    if rain > 0 or precipitation >= 0.2 or 51 <= code <= 67 or 80 <= code <= 82 or 95 <= code <= 99:
        return 'rainy'
    apparent = float(current.get('apparent_temperature', current.get('temperature_2m', 22)))
    if apparent >= 32:
        return 'hot'
    if apparent <= 18 or 71 <= code <= 77 or 85 <= code <= 86:
        return 'cold'
    return 'mild'


def current_weather(latitude: float, longitude: float, city: str, precision: str = 'city') -> dict:
    """Fetch actual current conditions and cache by location for a short TTL.

    Open-Meteo's public endpoint needs no key. Commercial deployments can set
    OPEN_METEO_FORECAST_URL to their licensed customer endpoint and
    OPEN_METEO_API_KEY for its credential.
    """
    lat, lon = round(float(latitude), 3), round(float(longitude), 3)
    timezone_name = CITY_TIMEZONES.get(city, 'Asia/Kolkata')
    key = (lat, lon, timezone_name)
    ttl = max(0, int(os.getenv('WEATHER_CACHE_TTL_SECONDS', '600')))
    now = time.monotonic()
    with _cache_lock:
        cached = _cache.get(key)
        if cached and cached[0] > now:
            return {**cached[1], 'cache_hit': True}

    params = {
        'latitude': lat,
        'longitude': lon,
        'current': 'temperature_2m,apparent_temperature,precipitation,rain,showers,weather_code',
        'timezone': timezone_name,
    }
    api_key = os.getenv('OPEN_METEO_API_KEY', '').strip()
    if api_key:
        params['apikey'] = api_key
    endpoint = os.getenv('OPEN_METEO_FORECAST_URL', 'https://api.open-meteo.com/v1/forecast')
    timeout = max(0.5, float(os.getenv('WEATHER_TIMEOUT_SECONDS', '4')))
    response = httpx.get(endpoint, params=params, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    current = payload.get('current')
    if not isinstance(current, dict) or current.get('temperature_2m') is None or current.get('weather_code') is None:
        raise ValueError('Weather provider returned incomplete current conditions')
    result = {
        'available': True,
        'provider': 'Open-Meteo',
        'attribution': 'Weather data: Open-Meteo (https://open-meteo.com/)',
        'city': city,
        'location_precision': precision,
        'timezone': payload.get('timezone') or timezone_name,
        'observed_at_local': current.get('time'),
        'temperature_c': float(current['temperature_2m']),
        'apparent_temperature_c': float(current.get('apparent_temperature', current['temperature_2m'])),
        'precipitation_mm': float(current.get('precipitation') or 0),
        'rain_mm': float(current.get('rain') or 0),
        'showers_mm': float(current.get('showers') or 0),
        'weather_code': int(current['weather_code']),
        'condition': _condition(current),
        'cache_hit': False,
    }
    if ttl:
        with _cache_lock:
            _cache[key] = (time.monotonic() + ttl, result)
    return result
