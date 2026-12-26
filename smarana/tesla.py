"""Tesla Fleet API calls made on the owner's behalf. Tesla rotates the refresh token on every
refresh, so the new one is saved straight away; losing it would mean signing in again."""

from __future__ import annotations

import time

import httpx

from . import store
from .config import TESLA_AUDIENCE, TESLA_AUTH_URL, TESLA_CLIENT_ID, TESLA_VIN


class TeslaError(Exception):
    pass


def access_token() -> str:
    tokens = store.load_tokens()
    if tokens.get("access_token") and tokens.get("expires_at", 0) > time.time() + 300:
        return tokens["access_token"]
    if not tokens.get("refresh_token"):
        raise TeslaError("No Tesla sign-in saved. Sign in again.")
    try:
        resp = httpx.post(
            TESLA_AUTH_URL,
            data={"grant_type": "refresh_token", "client_id": TESLA_CLIENT_ID, "refresh_token": tokens["refresh_token"]},
            timeout=20,
        )
    except httpx.RequestError as e:
        raise TeslaError(f"Could not reach Tesla: {e.__class__.__name__}") from e
    if resp.status_code != 200:
        raise TeslaError(f"Tesla token refresh failed ({resp.status_code}).")
    data = resp.json()
    tokens = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", tokens["refresh_token"]),
        "expires_at": time.time() + int(data.get("expires_in", 28800)),
    }
    store.save_tokens(tokens)
    return tokens["access_token"]


def current_location() -> tuple[float, float]:
    """Ask the car where it is right now. Fails with a readable message if the car is asleep."""
    try:
        resp = httpx.get(
            f"{TESLA_AUDIENCE}/api/1/vehicles/{TESLA_VIN}/vehicle_data",
            params={"endpoints": "location_data;drive_state"},
            headers={"Authorization": f"Bearer {access_token()}"},
            timeout=30,
        )
    except httpx.RequestError as e:
        raise TeslaError(f"Could not reach Tesla: {e.__class__.__name__}") from e
    if resp.status_code == 408:
        raise TeslaError("The car is asleep. Open the Tesla app to wake it, then try again.")
    if resp.status_code != 200:
        raise TeslaError(f"Tesla returned {resp.status_code}.")
    drive = resp.json()["response"].get("drive_state", {})
    if drive.get("latitude") is None:
        raise TeslaError("Tesla did not return a location.")
    return float(drive["latitude"]), float(drive["longitude"])
