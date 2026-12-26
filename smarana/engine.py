"""Listens to the car's telemetry on MQTT, keeps its latest state and runs the rules on every
update and on a timer (time-based rules such as "parked 15 minutes" need the timer, because a
parked car stops sending data)."""

from __future__ import annotations

import copy
import json
import logging
import threading
from dataclasses import asdict
from datetime import datetime

import paho.mqtt.client as mqtt

from . import notify, store
from .config import MQTT_HOST, MQTT_PORT, MQTT_TOPIC_BASE, TESLA_VIN, TICK_SECONDS, TIMEZONE
from .rules import CarState, Memory, evaluate

log = logging.getLogger("smarana.engine")

# Memory fields that record a reminder as sent, per alert kind.
_SENT_MARKS = {"nav": ["approach_alerted_at"], "gps": ["approach_alerted_at"], "parked": ["parked_alerted"], "low_battery": ["low_battery_alerted_on"]}


def _safe_log(kind: str, text: str) -> None:
    try:
        store.log_event(kind, text)
    except OSError:
        log.exception("event log write failed")


class Engine:
    def __init__(self) -> None:
        self.state = self._restore_state()
        self.memory = Memory()
        self.lock = threading.Lock()
        self._eval_lock = threading.Lock()  # one evaluation+delivery at a time, so a retry restore can't clobber a newer mark
        self.last_message_at: datetime | None = self.state.updated_at
        self.connected = False
        self._stop = threading.Event()
        self._client: mqtt.Client | None = None

    @staticmethod
    def _restore_state() -> CarState:
        saved = store.load_car_state()
        known = {f for f in CarState.__dataclass_fields__}
        times = ("updated_at", "location_at")
        state = CarState(**{k: v for k, v in saved.items() if k in known and k not in times})
        for k in times:
            if saved.get(k):
                setattr(state, k, datetime.fromisoformat(saved[k]))
        return state

    def _persist_state(self) -> None:
        data = asdict(self.state)
        for k in ("updated_at", "location_at"):
            v = getattr(self.state, k)
            data[k] = v.isoformat() if v else None
        store.save_car_state(data)

    # ---- telemetry input ----
    def apply_field(self, name: str, value, replayed: bool = False) -> None:
        """Copy one telemetry field into the car state. `value` is None when the car reports it invalid."""
        s = self.state
        if name == "Location":
            if value:
                s.lat, s.lon = value.get("latitude"), value.get("longitude")
                if not replayed:  # a retained message replayed on reconnect may be hours old
                    s.location_at = datetime.now(TIMEZONE)
        elif name == "DestinationLocation":
            s.dest_lat, s.dest_lon = (value.get("latitude"), value.get("longitude")) if value else (None, None)
        elif name == "MinutesToArrival":
            s.minutes_to_arrival = float(value) if value is not None else None
        elif name == "Gear":
            s.gear = value
        elif name == "DetailedChargeState":
            s.charge_state = value
        elif name in ("Soc", "BatteryLevel"):
            if value is not None:
                s.soc = float(value)
        else:
            return
        s.updated_at = datetime.now(TIMEZONE)

    def _on_message(self, _client, _userdata, msg) -> None:
        parts = msg.topic.split("/")
        # Topic shape: <base>/<VIN>/v/<Field>; connectivity and alerts topics are ignored.
        if len(parts) != 4 or parts[2] != "v":
            return
        if TESLA_VIN and parts[1] != TESLA_VIN:
            return
        try:
            value = json.loads(msg.payload) if msg.payload else None
        except ValueError:
            return
        with self.lock:
            self.last_message_at = datetime.now(TIMEZONE)
            self.apply_field(parts[3], value, replayed=bool(msg.retain))
            self._persist_state()
        self.run_rules()

    def _on_connect(self, client, _userdata, _flags, reason_code, _props) -> None:
        self.connected = not reason_code.is_failure
        client.subscribe(f"{MQTT_TOPIC_BASE}/#", qos=1)
        log.info("MQTT connected: %s", reason_code)

    def _on_disconnect(self, *_args) -> None:
        self.connected = False

    # ---- rules ----
    def run_rules(self) -> None:
        with self._eval_lock:
            settings = store.load_settings()
            with self.lock:
                before = copy.deepcopy(self.memory)
                alerts = evaluate(settings, self.state, self.memory, datetime.now(TIMEZONE))
            for a in alerts:
                try:
                    notify.send(settings["ntfy_topic"], a.title, a.message)
                except Exception as e:  # a failed push must not stop the engine
                    log.exception("push failed")
                    # Undo the "already sent" mark so the next evaluation retries this reminder.
                    with self.lock:
                        for f in _SENT_MARKS[a.kind]:
                            setattr(self.memory, f, getattr(before, f))
                    _safe_log("error", f"Push failed: {e}")
                    continue
                _safe_log(a.kind, f"{a.title}: {a.message}")

    def _ticker(self) -> None:
        while not self._stop.wait(TICK_SECONDS):
            try:
                self.run_rules()
            except Exception:
                log.exception("rule tick failed")

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "state": asdict(self.state),
                "memory": {k: v for k, v in asdict(self.memory).items() if k != "extra"},
                "last_message_at": self.last_message_at,
                "mqtt_connected": self.connected,
            }

    # ---- lifecycle ----
    def start(self) -> None:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="smarana-notifier")
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
        client.loop_start()
        self._client = client
        threading.Thread(target=self._ticker, daemon=True, name="smarana-ticker").start()

    def stop(self) -> None:
        self._stop.set()
        if self._client:
            self._client.loop_stop()
            self._client.disconnect()
