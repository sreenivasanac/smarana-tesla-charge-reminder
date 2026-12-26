"""Constants and environment-driven configuration. Change names, paths and defaults here."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

APP_NAME = "Smarana"
APP_TAGLINE = "Plug-in reminders for your Tesla"

TIMEZONE = ZoneInfo(os.environ.get("SMARANA_TIMEZONE", "America/Los_Angeles"))
DATA_DIR = Path(os.environ.get("SMARANA_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))

# Tesla Fleet API
TESLA_AUTH_URL = "https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token"  # token exchange/refresh; sign-in page stays on auth.tesla.com
TESLA_AUDIENCE = os.environ.get("TESLA_AUDIENCE", "https://fleet-api.prd.na.vn.cloud.tesla.com")
TESLA_CLIENT_ID = os.environ.get("TESLA_CLIENT_ID", "")
TESLA_VIN = os.environ.get("TESLA_VIN", "")

# MQTT broker that fleet-telemetry publishes to
MQTT_HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883"))
MQTT_TOPIC_BASE = os.environ.get("MQTT_TOPIC_BASE", "telemetry")

# Notifications
NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")

# Settings page login
SETTINGS_PASSWORD = os.environ.get("SMARANA_PASSWORD", "")
SESSION_SECRET = os.environ.get("SMARANA_SESSION_SECRET", "")

# Rule tuning that is not exposed in settings
HOME_PARKED_RADIUS_M = 200  # "parked at home" means within this distance of the home pin
NAV_DEST_MATCH_M = 300  # a navigation destination this close to home counts as "going home"
APPROACH_EPISODE_HOURS = 2  # an unfinished approach stops blocking new approach reminders after this
TICK_SECONDS = 30  # how often time-based rules (parked 15 min, low battery) are re-checked
