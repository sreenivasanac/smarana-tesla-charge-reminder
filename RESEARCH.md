# smarana-tesla-charge-reminder: research notes (2026-12-19)

Goal: between a chosen window (5–10 pm Pacific), when the Model Y is heading home
(nav destination = home, or GPS near home), remind me to plug in at the apartment's shared chargers.

## Is there a Tesla in-car App Store?
No. At the 2026-12-03 shareholder meeting Musk said "There aren't currently plans to have an
app marketplace"; Tesla plans phone/laptop screen projection instead (no date).
There is no SDK to run third-party code on the car's screen, and no test/sideload channel.
Sources: notateslaapp.com/news/5127, stuff.tv (2026-12-07), carboratory.com.

## What third parties can do: Tesla Fleet API (official)
- developer.tesla.com: register an app (personal account is fine), get Client ID/Secret, OAuth.
- Must host a public key at https://<domain>/.well-known/appspecific/com.tesla.3p.public-key.pem
  and call the register endpoint. Pair the virtual key to the car via https://tesla.com/_ak/<domain>.
- Fleet Telemetry: the car streams signals to *my own* public server (open-source server:
  github.com/teslamotors/fleet-telemetry). Needs firmware 2024.26+.
  Useful fields: Location, DestinationLocation, DestinationName, MinutesToArrival, MilesToArrival,
  Soc / BatteryLevel, DetailedChargeState (plugged in or not). Location fields need vehicle_location scope.
- Pricing: 150k streamed signals/$1, 1k commands/$1, 500 data polls/$1, 50 wakes/$1.
  $10/month free credit per account; this use case is ~cents/month.
- No API to show a text banner on the car screen. In-car signals available: navigation_request
  (pushes a destination onto the screen), and incoming SMS from the Bluetooth-paired phone
  show on the car screen.

## Existing products that already do part of this
- Tessie ($69.99/yr): geofence + "unplugged at location" alerts, automations.
- TeslaFi ($7.99/mo): plug-in reminder at a set time when at a location.
- TezLab Pro ($49.99/yr), Teslascope, Teslita: plug-in reminders after parking.
- TslrWise ($24.99/yr, not released yet): nightly home-and-unplugged reminder.
- TeslaMate (free, self-hosted) + Home Assistant: DIY geofence alerts.
None do "approaching home via nav ETA, inside a time window" before arrival as a first-class feature.

## Decisions so far
- 2026-12-19: alert on the phone only (push notification), not on the car screen.

## TeslaMate notes (docs.teslamate.org, checked 2026-12-19)
- Self-hosted (Docker: TeslaMate + Postgres + Grafana + MQTT broker). Latest 4.4.0 (2026-10-23).
- Personal accounts still use Tesla's unofficial Owner API by default; Fleet API optional
  (directly, or via the free MyTeslaMate proxy). Owner API could be shut off for individuals later.
- MQTT topics useful here: teslamate/cars/1/location, /geofence ("Home"), /plugged_in,
  /active_route (destination, minutes_to_arrival, miles_to_arrival).
- Docs include a Home Assistant "unplugged at 19:30" notification example.

## Setup done (2026-12-26)
- Owner chose the Fleet API route and is registering the app at developer.tesla.com.
- Domain: https://tesla-charge.pragnyalabs.com (static site at /var/www/tesla-charge on Hetzner).
  Public key served at /.well-known/appspecific/com.tesla.3p.public-key.pem.
  Private key: ~/apps/smarana-tesla-charge-reminder/secrets/tesla-private-key.pem on the server (600, never copied off).
- OAuth redirect URI: https://tesla-charge.pragnyalabs.com/auth/callback
- Retired charge.pragnyalabs.com (nginx conf moved to /home/agent/*.bak-20261226).
- 2026-12-26: owner approved the app (user OAuth tokens in local .env), virtual key paired.
  Car: Model Y, firmware 2026.44.25, fleet_telemetry_version 1.3.1, vehicle_command_protocol_required.
  vehicle_data test OK: battery, charging_state, GPS, active_route fields all readable.
- OAuth callback page: /var/www/tesla-charge/auth/callback/index.html (shows the one-time code).
