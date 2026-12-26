from datetime import datetime, timezone

import pytest

from app import weather


def test_city_local_timezone_and_daypart_boundaries():
    # 03:30 UTC is 09:00 in India; 17:00 UTC is 22:30 in India.
    morning = datetime(2026, 4, 6, 3, 30, tzinfo=timezone.utc)
    night = datetime(2026, 4, 6, 17, 0, tzinfo=timezone.utc)
    assert weather.local_time('Bengaluru', morning).hour == 9
    assert weather.daypart('Bengaluru', morning) == 'morning'
    assert weather.daypart('Mumbai', night) == 'night'


def test_weather_provider_result_is_cached_and_classified(monkeypatch):
    weather.clear_weather_cache()
    calls = []

    class Response:
        def raise_for_status(self): pass
        def json(self):
            return {'timezone': 'Asia/Kolkata', 'current': {
                'time': '2026-04-06T18:00', 'temperature_2m': 31,
                'apparent_temperature': 36, 'precipitation': 0, 'rain': 0,
                'showers': 0, 'weather_code': 1,
            }}

    def fake_get(url, params, timeout):
        calls.append((url, params, timeout))
        return Response()

    monkeypatch.setattr(weather.httpx, 'get', fake_get)
    first = weather.current_weather(12.9716, 77.5946, 'Bengaluru', 'city')
    second = weather.current_weather(12.9716, 77.5946, 'Bengaluru', 'city')
    assert first['condition'] == 'hot'
    assert first['location_precision'] == 'city'
    assert second['cache_hit'] is True
    assert len(calls) == 1
    assert calls[0][1]['timezone'] == 'Asia/Kolkata'
    assert 'weather_code' in calls[0][1]['current']


def test_weather_api_failure_does_not_return_guessed_conditions(monkeypatch):
    weather.clear_weather_cache()
    def unavailable(*args, **kwargs): raise TimeoutError('provider down')
    monkeypatch.setattr(weather.httpx, 'get', unavailable)
    with pytest.raises(TimeoutError):
        weather.current_weather(12.9716, 77.5946, 'Bengaluru')
    weather.clear_weather_cache()
