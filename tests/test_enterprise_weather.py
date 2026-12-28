"""A state-specific forecast must never fall back to a different state's city."""
from io import BytesIO
import json
import pandas as pd

from src import react_weather, weather


def test_wrong_state_lookup_cannot_supply_team_forecast(monkeypatch):
    teams = pd.DataFrame([dict(team_name="South", city="Columbus", state="OH")])
    wrong = dict(country_code="US", admin1="Georgia", name="Columbus", latitude=32.46, longitude=-84.98)
    calls = []

    def response(request, timeout):
        return BytesIO(json.dumps(dict(results=[wrong])).encode())

    def daily(*args):
        calls.append(args)
        return pd.DataFrame()

    monkeypatch.setattr(weather, "urlopen", response)
    monkeypatch.setattr(weather, "fetch_weekly_weather", daily)
    weather.geocode_weather_city.clear()
    try:
        rows, _, errors, _ = react_weather.weather_window(teams, {})
        assert not calls, calls
        assert rows.empty and len(errors)==1 and "state" in errors[0].lower()
        # Preserve the legacy selector's behavior.
        actual, _ = weather.weather_area_for_team(teams.iloc[0])
        assert actual["label"] == "Columbus, Georgia"
    finally:
        weather.geocode_weather_city.clear()
