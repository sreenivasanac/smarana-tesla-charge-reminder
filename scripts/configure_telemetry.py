"""Tell the car to stream the fields Smarana needs to our telemetry server.

Tesla requires the config to be signed with the app's private key, which Tesla's own
vehicle-command proxy does. This starts the proxy in Docker for the one request, then stops it.
Run on the server from the project folder:  uv run python scripts/configure_telemetry.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from smarana import tesla  # noqa: E402
from smarana.config import TESLA_AUDIENCE, TESLA_VIN  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ROOT / "secrets"
TELEMETRY_HOST = os.environ.get("TELEMETRY_HOST", "tesla-telemetry.pragnyalabs.com")
TELEMETRY_PORT = 4443
PROXY_IMAGE = "tesla/vehicle-command:0.4.1"
PROXY_PORT = 4444
CONFIG_DAYS = 330  # the car drops the config after `exp`; re-run this script before then

# Streamed only when a value changes, and no more often than the interval.
FIELDS = {
    "Location": {"interval_seconds": 10},
    "DestinationLocation": {"interval_seconds": 30},
    "MinutesToArrival": {"interval_seconds": 15},
    "Gear": {"interval_seconds": 1},
    "DetailedChargeState": {"interval_seconds": 1},
    "Soc": {"interval_seconds": 120},
}


def ensure_proxy_cert() -> Path:
    d = SECRETS / "proxy"
    d.mkdir(mode=0o700, exist_ok=True)
    if not (d / "tls-cert.pem").exists():
        subprocess.run(
            ["openssl", "req", "-x509", "-nodes", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:secp384r1",
             "-keyout", str(d / "tls-key.pem"), "-out", str(d / "tls-cert.pem"), "-sha256", "-days", "3650",
             "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost"],
            check=True, capture_output=True,
        )
    subprocess.run([str(ROOT / "scripts" / "container_access.sh")], check=True)
    return d / "tls-cert.pem"


def main() -> None:
    cert = ensure_proxy_cert()
    ca = (SECRETS / "telemetry" / "ca.crt").read_text()
    token = tesla.access_token()
    body = {
        "vins": [TESLA_VIN],
        "config": {
            "hostname": TELEMETRY_HOST,
            "port": TELEMETRY_PORT,
            "ca": ca,
            "fields": FIELDS,
            "alert_types": [],
            "exp": int(time.time()) + CONFIG_DAYS * 86400,
        },
    }
    name = "smarana-cmd-proxy"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{PROXY_PORT}:4443",
         "-v", f"{SECRETS}:/config:ro", PROXY_IMAGE,
         "-tls-key", "/config/proxy/tls-key.pem", "-cert", "/config/proxy/tls-cert.pem",
         "-key-file", "/config/tesla-private-key.pem", "-host", "0.0.0.0", "-port", "4443"],
        check=True, capture_output=True,
    )
    try:
        for _ in range(30):
            try:
                resp = httpx.post(
                    f"https://localhost:{PROXY_PORT}/api/1/vehicles/fleet_telemetry_config",
                    json=body, headers={"Authorization": f"Bearer {token}"}, verify=str(cert), timeout=60,
                )
                break
            except httpx.ConnectError:
                time.sleep(1)
        else:
            raise SystemExit("Proxy did not start")
        print("configure:", resp.status_code, resp.text[:800])
        result = resp.json().get("response", {}) if resp.status_code == 200 else {}
        if resp.status_code != 200 or TESLA_VIN in str(result.get("skipped_vehicles", {})):
            raise SystemExit(f"Tesla did not apply the config ({resp.status_code}).")
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)

    check = httpx.get(f"{TESLA_AUDIENCE}/api/1/vehicles/{TESLA_VIN}/fleet_telemetry_config", headers={"Authorization": f"Bearer {token}"}, timeout=30)
    data = check.json().get("response", check.json())
    if isinstance(data, dict) and isinstance(data.get("config"), dict):
        data["config"].pop("ca", None)
    print("current:", json.dumps(data)[:800])


if __name__ == "__main__":
    main()
