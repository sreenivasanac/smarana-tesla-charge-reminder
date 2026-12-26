"""Settings page behind a single password, plus the app entry point (runs the engine too)."""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from . import notify, store, tesla
from .config import APP_NAME, APP_TAGLINE, HOME_PARKED_RADIUS_M, SESSION_SECRET, SETTINGS_PASSWORD, TIMEZONE
from .engine import Engine
from .rules import distance_home, is_plugged

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
engine = Engine()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not SETTINGS_PASSWORD or not SESSION_SECRET:
        raise RuntimeError("Set SMARANA_PASSWORD and SMARANA_SESSION_SECRET")
    engine.start()
    yield
    engine.stop()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or "unset", https_only=True, same_site="lax", max_age=60 * 60 * 24 * 90)


def _authed(request: Request) -> bool:
    return request.session.get("ok") is True


def _ago(ts: datetime | None) -> str:
    if not ts:
        return "never"
    secs = int((datetime.now(TIMEZONE) - ts).total_seconds())
    if secs < 90:
        return f"{secs}s ago"
    if secs < 5400:
        return f"{secs // 60} min ago"
    return f"{secs // 3600} h ago"


def _gear_label(g: str | None) -> str:
    return {"ShiftStateP": "Parked", "ShiftStateD": "Driving", "ShiftStateR": "Reverse", "ShiftStateN": "Neutral"}.get(g or "", "Asleep or unknown")


def _status(settings: dict) -> dict:
    snap = engine.snapshot()
    st = engine.state
    dist = distance_home(settings, st)
    plugged = is_plugged(st)
    return {
        "feed": _ago(snap["last_message_at"]),
        "mqtt": snap["mqtt_connected"],
        "soc": None if st.soc is None else round(st.soc),
        "plugged": {True: "Plugged in", False: "Not plugged in", None: "Unknown"}[plugged],
        "gear": _gear_label(st.gear),
        "distance": None if dist is None else (f"{round(dist)} m" if dist < 1000 else f"{dist / 1609.34:.1f} mi"),
        "at_home": dist is not None and dist <= HOME_PARKED_RADIUS_M,
        "eta": None if st.minutes_to_arrival is None else round(st.minutes_to_arrival),
    }


def _page(request: Request, flash: str | None = None, error: str | None = None) -> HTMLResponse:
    settings = store.load_settings()
    return templates.TemplateResponse(
        request,
        "settings.html",
        {"s": settings, "status": _status(settings), "events": store.recent_events(15), "flash": flash, "error": error, "app_name": APP_NAME, "tagline": APP_TAGLINE},
    )


@app.get("/app", response_class=HTMLResponse)
def home(request: Request, flash: str | None = None, error: str | None = None):
    if not _authed(request):
        return templates.TemplateResponse(request, "login.html", {"app_name": APP_NAME, "tagline": APP_TAGLINE, "error": None})
    return _page(request, flash, error)


@app.post("/app/login")
def login(request: Request, password: str = Form(...)):
    if secrets.compare_digest(password.encode(), SETTINGS_PASSWORD.encode()):
        request.session["ok"] = True
        return RedirectResponse("/app", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"app_name": APP_NAME, "tagline": APP_TAGLINE, "error": "Wrong password."}, status_code=401)


@app.post("/app/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/app", status_code=303)


def _hhmm(v: str) -> str:
    h, m = v.strip().split(":")
    if not (0 <= int(h) < 24 and 0 <= int(m) < 60):
        raise ValueError(v)
    return f"{int(h):02d}:{int(m):02d}"


@app.post("/app/settings")
async def save(request: Request):
    if not _authed(request):
        return RedirectResponse("/app", status_code=303)
    form = await request.form()
    s = store.load_settings()
    try:
        s["window_start"] = _hhmm(form["window_start"])
        s["window_end"] = _hhmm(form["window_end"])
        s["nav_enabled"] = "nav_enabled" in form
        s["eta_minutes"] = max(1, min(30, int(form["eta_minutes"])))
        s["gps_enabled"] = "gps_enabled" in form
        s["radius_m"] = max(100, min(10000, int(form["radius_m"])))
        s["parked_enabled"] = "parked_enabled" in form
        s["parked_minutes"] = max(1, min(240, int(form["parked_minutes"])))
        s["battery_gate_pct"] = max(5, min(100, int(form["battery_gate_pct"])))
        s["low_battery_enabled"] = "low_battery_enabled" in form
        s["low_battery_pct"] = max(5, min(100, int(form["low_battery_pct"])))
        s["low_battery_window_start"] = _hhmm(form["low_battery_window_start"])
        s["low_battery_window_end"] = _hhmm(form["low_battery_window_end"])
        s["paused"] = "paused" in form
    except (KeyError, ValueError):
        return _page(request, error="Check the values: times as HH:MM, numbers only.")
    store.save_settings(s)
    return RedirectResponse("/app?flash=Saved", status_code=303)


@app.post("/app/home-from-car")
def home_from_car(request: Request):
    if not _authed(request):
        return RedirectResponse("/app", status_code=303)
    st = engine.state
    # Prefer the live feed (free, and the car is awake if it sent data recently); else ask Tesla.
    fresh = st.location_at is not None and (datetime.now(TIMEZONE) - st.location_at).total_seconds() < 600
    try:
        if fresh and st.lat is not None and st.lon is not None:
            lat, lon = st.lat, st.lon
        else:
            lat, lon = tesla.current_location()
    except tesla.TeslaError as e:
        return RedirectResponse(f"/app?error={e}", status_code=303)
    s = store.load_settings()
    s["home"] = {"lat": round(lat, 6), "lon": round(lon, 6)}
    store.save_settings(s)
    store.log_event("settings", "Home set from the car's location")
    return RedirectResponse("/app?flash=Home set to the car's current location", status_code=303)


@app.post("/app/test")
def test_push(request: Request):
    if not _authed(request):
        return RedirectResponse("/app", status_code=303)
    s = store.load_settings()
    try:
        notify.send(s["ntfy_topic"], "Test from Smarana", "Notifications work. You'll get plug-in reminders here.")
    except Exception as e:
        return RedirectResponse(f"/app?error=Push failed: {e}", status_code=303)
    store.log_event("test", "Test notification sent")
    return RedirectResponse("/app?flash=Test notification sent", status_code=303)


@app.get("/app/healthz")
def healthz():
    snap = engine.snapshot()
    return {"ok": True, "mqtt_connected": snap["mqtt_connected"], "last_message_at": snap["last_message_at"]}
