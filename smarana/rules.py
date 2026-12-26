"""Reminder rules. Pure logic: given settings, the car's latest state and memory of what was
already sent, decide which notifications to send now. No I/O here, so it is easy to test."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from .config import APPROACH_EPISODE_HOURS, HOME_PARKED_RADIUS_M, NAV_DEST_MATCH_M

DEFAULT_SETTINGS: dict = {
    "home": None,  # {"lat": float, "lon": float}
    "window_start": "17:00",
    "window_end": "22:00",
    "nav_enabled": True,
    "eta_minutes": 3,
    "gps_enabled": True,
    "radius_m": 800,
    "parked_enabled": True,
    "parked_minutes": 15,
    "battery_gate_pct": 100,  # 100 = remind whatever the battery level
    "low_battery_enabled": False,
    "low_battery_pct": 50,
    "low_battery_window_start": "17:00",
    "low_battery_window_end": "22:00",
    "ntfy_topic": "",
    "paused": False,
}


@dataclass
class CarState:
    lat: float | None = None
    lon: float | None = None
    dest_lat: float | None = None
    dest_lon: float | None = None
    minutes_to_arrival: float | None = None
    gear: str | None = None  # e.g. "ShiftStateP", "ShiftStateD"; None when unknown or asleep
    charge_state: str | None = None  # e.g. "DetailedChargeStateDisconnected"
    soc: float | None = None
    updated_at: datetime | None = None
    location_at: datetime | None = None  # when lat/lon last changed (updated_at moves for any field)


@dataclass
class Memory:
    """What the rules remember between evaluations, so each reminder fires once per episode."""

    was_outside_radius: bool = True
    entered_radius: bool = False  # inside the radius at some point during this trip
    approach_alerted_at: datetime | None = None
    parked_since: datetime | None = None
    parked_alerted: bool = False
    low_battery_alerted_on: str | None = None  # date string of the last low-battery reminder
    extra: dict = field(default_factory=dict)


@dataclass
class Alert:
    kind: str  # "nav", "gps", "parked", "low_battery"
    title: str
    message: str


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _parse_hhmm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def in_window(now: datetime, start: str, end: str) -> bool:
    """True when the local time of `now` is inside [start, end). Handles windows that cross midnight."""
    t, s, e = now.time(), _parse_hhmm(start), _parse_hhmm(end)
    if s <= e:
        return s <= t < e
    return t >= s or t < e


def is_plugged(state: CarState) -> bool | None:
    """None when the plug state is unknown, so the rules stay quiet instead of guessing."""
    if not state.charge_state or state.charge_state.endswith("Unknown"):
        return None
    return not state.charge_state.endswith("Disconnected")


def is_driving(state: CarState) -> bool:
    return bool(state.gear) and state.gear.endswith(("D", "R", "N"))


def is_parked(state: CarState) -> bool:
    # The car reports P while awake; once it sleeps the gear stops arriving and is cleared to None.
    return state.gear is None or state.gear.endswith("P")


def distance_home(settings: dict, state: CarState) -> float | None:
    home = settings.get("home")
    if not home or state.lat is None or state.lon is None:
        return None
    return haversine_m(home["lat"], home["lon"], state.lat, state.lon)


def _battery_text(state: CarState) -> str:
    return f" Battery {round(state.soc)}%." if state.soc is not None else ""


def evaluate(settings: dict, state: CarState, mem: Memory, now: datetime) -> list[Alert]:
    """Update `mem` in place and return the alerts to send now. `now` must be timezone-aware local time."""
    alerts: list[Alert] = []
    if settings.get("paused"):
        return alerts
    dist = distance_home(settings, state)
    if dist is None:
        return alerts

    plugged = is_plugged(state)
    radius = float(settings["radius_m"])
    window = in_window(now, settings["window_start"], settings["window_end"])
    gate = float(settings["battery_gate_pct"])
    battery_ok_to_remind = gate >= 100 or state.soc is None or state.soc < gate

    # An approach episode ends when the car drives back out of the area after being inside it,
    # when it parks at home, or after APPROACH_EPISODE_HOURS (e.g. it turned around before arriving).
    if dist > radius * 1.5 and mem.entered_radius:
        mem.entered_radius = False
        mem.approach_alerted_at = None
    if mem.approach_alerted_at and now - mem.approach_alerted_at > timedelta(hours=APPROACH_EPISODE_HOURS):
        mem.approach_alerted_at = None
    if dist > radius * 1.5:
        mem.was_outside_radius = True

    # --- Approaching home: navigation ETA or entering the GPS radius ---
    if window and plugged is False and battery_ok_to_remind and mem.approach_alerted_at is None and is_driving(state):
        nav_home = (
            state.dest_lat is not None
            and state.dest_lon is not None
            and settings["home"] is not None
            and haversine_m(settings["home"]["lat"], settings["home"]["lon"], state.dest_lat, state.dest_lon) <= NAV_DEST_MATCH_M
        )
        if settings["nav_enabled"] and nav_home and state.minutes_to_arrival is not None and 0 <= state.minutes_to_arrival <= float(settings["eta_minutes"]):
            alerts.append(Alert("nav", "Plug in when you park", f"About {max(1, round(state.minutes_to_arrival))} min from home and not charging.{_battery_text(state)}"))
            mem.approach_alerted_at = now
        elif settings["gps_enabled"] and dist <= radius and mem.was_outside_radius:
            alerts.append(Alert("gps", "Almost home: plug in", f"{round(dist)} m from home and not charging.{_battery_text(state)}"))
            mem.approach_alerted_at = now
    if dist <= radius:
        mem.entered_radius = True
        if not is_driving(state):
            mem.was_outside_radius = False

    # --- Parked at home ---
    at_home_parked = dist <= HOME_PARKED_RADIUS_M and is_parked(state)
    if at_home_parked:
        mem.approach_alerted_at = None  # arriving home ends the approach episode
    if at_home_parked and plugged is False:
        if mem.parked_since is None:
            mem.parked_since = now
    else:
        mem.parked_since = None
        mem.parked_alerted = False

    if (
        settings["parked_enabled"]
        and mem.parked_since is not None
        and not mem.parked_alerted
        and window
        and battery_ok_to_remind
        and now - mem.parked_since >= timedelta(minutes=float(settings["parked_minutes"]))
    ):
        alerts.append(Alert("parked", "Car is still unplugged", f"Parked at home and not charging.{_battery_text(state)}"))
        mem.parked_alerted = True

    # --- Optional: parked at home with low battery, once a day inside its own window ---
    today = now.date().isoformat()
    if (
        settings["low_battery_enabled"]
        and at_home_parked
        and plugged is False
        and state.soc is not None
        and state.soc < float(settings["low_battery_pct"])
        and in_window(now, settings["low_battery_window_start"], settings["low_battery_window_end"])
        and mem.low_battery_alerted_on != today
    ):
        alerts.append(Alert("low_battery", f"Battery low: {round(state.soc)}%", f"Parked at home below {settings['low_battery_pct']}% and not charging."))
        mem.low_battery_alerted_on = today

    return alerts
