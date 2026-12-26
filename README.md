# smarana-tesla-charge-reminder

A phone notification that reminds you to plug in your Tesla, sent while you're driving home in the evening. Built for one Model Y owner whose apartment has shared chargers. *Smarana* is Sanskrit for remembering.

Live settings page (password protected): https://tesla-charge.pragnyalabs.com/app

## What it does

Inside a time window you set (default 5–10 pm Pacific), and only when the car is not plugged in:

- **Navigating home:** a push when navigation says home is N minutes away (default 3).
- **Near home by GPS:** a push when the car drives into a radius around home (default 800 m), even without navigation.
- **Parked and still unplugged:** a backup push after the car has been parked at home for N minutes (default 15).
- **Low battery at home (optional):** a push when the car is parked at home below X%, once a day inside its own window.
- An optional battery threshold applies to the first three. At 100 they remind whatever the battery level.

Each reminder fires once per drive or parking session. If the plug state is unknown, nothing is sent.

## How it works

Tesla has no in-car app store, so this uses Tesla's official [Fleet API](https://developer.tesla.com/docs/fleet-api) and [Fleet Telemetry](https://github.com/teslamotors/fleet-telemetry):

```
Car ──mTLS:4443──▶ fleet-telemetry ──MQTT──▶ smarana (rules) ──▶ ntfy.sh ──▶ phone
                                                  ▲
                                   settings page (FastAPI, /app)
```

- The car streams only the fields this needs, and only when they change: location, navigation destination, minutes to arrival, gear, charge state and battery %.
- `smarana/rules.py` holds all the reminder logic as pure functions, with tests in `tests/`.
- Pushes go through [ntfy](https://ntfy.sh) on a long random topic.

## Status

- Verified on 2026-12-26:
  - the car streams to the server over cellular;
  - the settings page works at phone width;
  - the test push reaches ntfy;
  - all 12 rule tests pass.
- Not yet verified: a real reminder on a real evening drive home.

## Quick start (own deployment)

You need a Tesla developer app at developer.tesla.com, a domain, and a server with a public port for telemetry.

```bash
uv sync
uv run pytest
```

On the server:

1. Put the app's public key at `https://<domain>/.well-known/appspecific/com.tesla.3p.public-key.pem` and call Tesla's `partner_accounts` register endpoint.
2. Sign in once with OAuth and pair the virtual key: `https://tesla.com/_ak/<domain>`.
3. Fill `.env` with `TESLA_CLIENT_ID`, `TESLA_VIN`, `TESLA_USER_REFRESH_TOKEN`, `SMARANA_PASSWORD`, `SMARANA_SESSION_SECRET` and `SMARANA_DATA_DIR`. `smarana/config.py` lists the rest.
4. Run these:
   ```bash
   ./scripts/make_certs.sh tesla-telemetry.<domain> secrets/telemetry   # private CA + server cert
   ./scripts/container_access.sh                                         # lets Tesla's containers read their keys
   (cd deploy && docker compose -p smarana up -d)                        # fleet-telemetry + mosquitto
   sudo cp deploy/systemd/smarana.service /etc/systemd/system/ && sudo systemctl enable --now smarana
   uv run python scripts/configure_telemetry.py                          # sign and send the streaming config to the car
   ```
5. Proxy `/app` on your site to `127.0.0.1:8090`.

## Layout

| Path | What |
|---|---|
| `smarana/rules.py` | reminder rules (pure, tested) |
| `smarana/engine.py` | MQTT listener, car state, timer for time-based rules |
| `smarana/web.py`, `smarana/templates/` | settings page and app entry point |
| `smarana/tesla.py` | token refresh and on-demand location |
| `deploy/` | docker compose (fleet-telemetry, mosquitto), systemd unit |
| `scripts/` | certificates, container file access, telemetry config |

## Data

- **Stored on the server** in `data/`, files mode 600:
  - your settings, including the home pin;
  - Tesla tokens;
  - a short event log.
- **Location** is kept only as the latest value in memory and is never logged.
- **Sent to ntfy.sh:** only the reminder text.

## Cost

- Tesla charges per streamed signal, about $0.006 per hour of driving. Tesla's $10 monthly credit covers this.
- ntfy.sh is free.

## Licence

MIT
