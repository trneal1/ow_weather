#!/usr/bin/python3
"""
Weather display script using tft_terminal.py.

Fetches temperature/humidity from local ESP sensors and current conditions
from OpenWeatherMap, then renders them on an ESP8266 TFT Terminal display.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Optional

import requests

from tft_terminal import TFTError, TFTTerminal

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

BG_COLOR = "#000000"
DISPLAY_HOST = "127.0.0.1"
DISPLAY_PORT = 9999              # tft_terminal.py / ESP8266 TCP Terminal default
DISPLAY_TYPE = "ili9341"         # landscape default is 320x240
DISPLAY_TIMEOUT = 10.0
DISPLAY_REQUIRE_RESPONSES = False
POLL_INTERVAL_SECS = 2 * 60       # normal sleep between updates
RETRY_INTERVAL_SECS = 60          # sleep after any error before retrying

SENSOR_URLS = {
    "a": "http://esp_th_a.lan/temp",
    "g": "http://esp_th_g.lan/temp",
    "d": "http://esp_th_d.lan/temp",
    "u": "http://esp_th_u.lan/temp",
}

WEATHER_URL = (
    "http://api.openweathermap.org/data/2.5/weather"
    "?lat=35.972440&lon=-78.471870"
    "&APPID=af97131a6dddc89d7e21bd1c05ff0de1"
    "&units=imperial"
)

HTTP_TIMEOUT = 10  # seconds

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def fetch_sensor(name: str, url: str) -> dict:
    """
    Fetch a local ESP sensor endpoint and parse its whitespace-delimited
    response into a dict with keys 'temp' and 'humidity'.

    Returns an empty dict on any failure so callers can use .get() safely.
    """
    try:
        resp = requests.get(url, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        parts = resp.text.split()
        # Expected format: "temp 72.3 label humidity 45.1 ..."
        if len(parts) < 4:
            log.warning("Sensor %s: unexpected response %r", name, resp.text)
            return {}
        return {"temp": parts[1][:5], "humidity": parts[3][:5]}
    except requests.exceptions.Timeout:
        log.warning("Sensor %s: request timed out", name)
    except requests.exceptions.ConnectionError as exc:
        log.warning("Sensor %s: connection error – %s", name, exc)
    except requests.exceptions.RequestException as exc:
        log.warning("Sensor %s: HTTP error – %s", name, exc)
    return {}


def fetch_weather() -> tuple[str, Optional[dict]]:
    """
    Fetch current weather from OpenWeatherMap.

    Returns (raw_text, parsed_json). parsed_json is None on failure.
    """
    try:
        resp = requests.get(WEATHER_URL, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if "main" not in data:
            log.error("Weather API response missing 'main' key: %s", data)
            return resp.text, None
        return resp.text, data
    except requests.exceptions.Timeout:
        log.warning("Weather API: request timed out")
    except requests.exceptions.ConnectionError as exc:
        log.warning("Weather API: connection error – %s", exc)
    except requests.exceptions.RequestException as exc:
        log.warning("Weather API: HTTP error – %s", exc)
    except json.JSONDecodeError as exc:
        log.error("Weather API: invalid JSON – %s", exc)
    return "", None


def safe_get(data, *keys, default=None):
    """Safely traverse nested dict/list keys, returning default if any key is missing."""
    node = data
    for key in keys:
        if isinstance(node, dict):
            if key not in node:
                log.debug("Missing key path %s in data", keys)
                return default
            node = node[key]
        elif isinstance(node, list) and isinstance(key, int):
            if key < 0 or key >= len(node):
                log.debug("Missing list index path %s in data", keys)
                return default
            node = node[key]
        else:
            log.debug("Cannot traverse key path %s in data", keys)
            return default
    return node


def draw_text(tft: TFTTerminal, size: int, x: int, y: int, text: str, color: str) -> None:
    """Small wrapper matching the old command order: size, x, y, text."""
    tft.text(x, y, str(text), color=color, size=size)


def render_display(tft: TFTTerminal, sensors: dict, weather: dict) -> None:
    """Send all rendering commands to the display via tft_terminal.py."""

    # --- Setup ---
    # tft_terminal validates coordinates, colors and sizes before sending JSON.
    # The terminal is opened in fire-and-forget mode, so these commands never
    # wait for acknowledgements from the firmware.
    tft.set_background(BG_COLOR)
    tft.clear()

    # --- Sensor corners ---
    def sensor_block(name: str, x: int, y: int) -> None:
        s = sensors.get(name, {})
        temp = s.get("temp", "??")
        humidity = s.get("humidity", "??")
        draw_text(tft, 3, x, y, temp, "orange")
        draw_text(tft, 2, x, y + 30, f"{humidity}%", "orange")

    sensor_block("a", 0, 0)
    sensor_block("g", 230, 0)
    sensor_block("u", 0, 193)
    sensor_block("d", 230, 193)

    # --- Current weather ---
    main = safe_get(weather, "main", default={})
    wind = safe_get(weather, "wind", default={})
    clouds = safe_get(weather, "clouds", default={})

    description = safe_get(weather, "weather", 0, "description", default="unknown")
    temp = float(safe_get(main, "temp", default=0.0))
    temp_max = float(safe_get(main, "temp_max", default=0.0))
    temp_min = float(safe_get(main, "temp_min", default=0.0))
    humidity = float(safe_get(main, "humidity", default=0.0))
    pressure = float(safe_get(main, "pressure", default=0.0))
    feels_like = float(safe_get(main, "feels_like", default=0.0))
    visibility = float(safe_get(weather, "visibility", default=0))
    wind_speed = float(safe_get(wind, "speed", default=0.0))
    wind_gust = float(safe_get(wind, "gust", default=wind_speed))
    wind_deg = float(safe_get(wind, "deg", default=0.0))
    cloud_pct = float(safe_get(clouds, "all", default=0))

    draw_text(tft, 8, 0, 75, f"{temp:.1f}", "green")
    draw_text(tft, 3, 240, 75, f"{temp_max:.1f}", "red")
    draw_text(tft, 3, 240, 115, f"{temp_min:.1f}", "blue")
    draw_text(tft, 2, 50, 150, f"{humidity:.2f}%   {pressure:.0f} mb", "green")
    draw_text(tft, 2, 0, 50, f" {description.upper()} ({cloud_pct:.0f}%)", "green")
    draw_text(
        tft,
        2,
        0,
        170,
        f"{wind_speed:.0f}/{wind_gust:.0f} mph @{wind_deg:.0f} deg {visibility / 1000.0:.1f} km",
        "green",
    )
    draw_text(tft, 3, 110, 202, f"{feels_like:.2f}", "green")

    # --- Timestamp & staleness colouring ---
    update_time = time.strftime("%H:%M", time.localtime())
    data_ts = int(safe_get(weather, "dt", default=0) or 0)
    delta_mins = int((time.time() - data_ts) / 60) if data_ts else 999

    if delta_mins <= 10:
        timestamp_color = "green"
    elif delta_mins <= 20:
        timestamp_color = "yellow"
    else:
        timestamp_color = "red"

    draw_text(tft, 3, 110, 0, update_time, timestamp_color)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def main() -> None:
    last_weather_data: Optional[dict] = None
    last_weather_text = ""

    log.info("Starting display loop")

    while True:
        try:
            with TFTTerminal(
                DISPLAY_HOST,
                port=DISPLAY_PORT,
                display=DISPLAY_TYPE,
                timeout=DISPLAY_TIMEOUT,
                require_responses=DISPLAY_REQUIRE_RESPONSES,
            ) as tft:
                log.info(
                    "Display connected: %s:%s display=%s responses_required=%s",
                    DISPLAY_HOST,
                    DISPLAY_PORT,
                    DISPLAY_TYPE,
                    DISPLAY_REQUIRE_RESPONSES,
                )

                # -- Sensors (partial failures are tolerated) --
                sensors = {name: fetch_sensor(name, url) for name, url in SENSOR_URLS.items()}

                # -- Weather (use cached value if fetch fails) --
                weather_text, data = fetch_weather()
                if data is not None:
                    last_weather_data = data
                    last_weather_text = weather_text
                elif last_weather_data is not None:
                    log.warning("Weather fetch failed; using cached data")

                if last_weather_data is None:
                    log.error("No weather data available yet – skipping render")
                    time.sleep(RETRY_INTERVAL_SECS)
                    continue

                # -- Render --
                render_display(tft, sensors, last_weather_data)
                log.info("Display updated successfully")

                time.sleep(POLL_INTERVAL_SECS)

        except TFTError as exc:
            log.error(
                "Display error for %s:%s – %s",
                DISPLAY_HOST,
                DISPLAY_PORT,
                exc,
            )
            time.sleep(RETRY_INTERVAL_SECS)
        except Exception as exc:
            log.exception("Unexpected error: %s – restarting", exc)
            time.sleep(RETRY_INTERVAL_SECS)


if __name__ == "__main__":
    main()
