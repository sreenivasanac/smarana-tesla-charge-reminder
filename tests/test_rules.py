from datetime import datetime, timedelta

from smarana.config import TIMEZONE
from smarana.rules import DEFAULT_SETTINGS, CarState, Memory, evaluate, in_window

HOME = {"lat": 37.4000, "lon": -122.1000}
FAR = (37.5000, -122.1000)  # ~11 km north
NEAR = (37.4050, -122.1000)  # ~556 m north
AT_HOME = (37.4001, -122.1000)  # ~11 m


def settings(**kw):
    return {**DEFAULT_SETTINGS, "home": HOME, "ntfy_topic": "t", **kw}


def at(h, m=0):
    return datetime(2026, 12, 26, h, m, tzinfo=TIMEZONE)


def car(pos, gear: str | None = "ShiftStateD", charge: str | None = "DetailedChargeStateDisconnected", soc=50.0, **kw):
    return CarState(lat=pos[0], lon=pos[1], gear=gear, charge_state=charge, soc=soc, **kw)


def test_window_simple_and_overnight():
    assert in_window(at(17), "17:00", "22:00")
    assert not in_window(at(22), "17:00", "22:00")
    assert in_window(at(23), "22:00", "02:00")
    assert in_window(at(1), "22:00", "02:00")
    assert not in_window(at(3), "22:00", "02:00")


def test_gps_alert_once_when_entering_radius():
    s, mem = settings(), Memory()
    assert evaluate(s, car(FAR), mem, at(18)) == []
    alerts = evaluate(s, car(NEAR), mem, at(18, 5))
    assert [a.kind for a in alerts] == ["gps"]
    assert evaluate(s, car(NEAR), mem, at(18, 6)) == []


def test_no_alert_outside_window_or_when_plugged():
    s = settings()
    mem = Memory()
    evaluate(s, car(FAR), mem, at(15))
    assert evaluate(s, car(NEAR), mem, at(15, 5)) == []
    mem = Memory()
    evaluate(s, car(FAR, charge="DetailedChargeStateCharging"), mem, at(18))
    assert evaluate(s, car(NEAR, charge="DetailedChargeStateCharging"), mem, at(18, 5)) == []


def test_unknown_plug_state_stays_quiet():
    mem = Memory()
    evaluate(settings(), car(FAR, charge=None), mem, at(18))
    assert evaluate(settings(), car(NEAR, charge=None), mem, at(18, 5)) == []


def test_nav_eta_alert_before_radius():
    s, mem = settings(), Memory()
    st = car(FAR, dest_lat=HOME["lat"], dest_lon=HOME["lon"], minutes_to_arrival=2.5)
    assert [a.kind for a in evaluate(s, st, mem, at(19))] == ["nav"]
    # Entering the radius on the same drive does not alert again.
    assert evaluate(s, car(NEAR), mem, at(19, 3)) == []


def test_nav_to_somewhere_else_does_not_alert():
    st = car(FAR, dest_lat=37.0, dest_lon=-121.0, minutes_to_arrival=2)
    assert evaluate(settings(gps_enabled=False), st, Memory(), at(19)) == []


def test_leaving_home_does_not_alert():
    s, mem = settings(), Memory()
    evaluate(s, car(AT_HOME, gear="ShiftStateP"), mem, at(18))
    assert evaluate(s, car(NEAR), mem, at(18, 1)) == []


def test_parked_backup_after_minutes_and_once():
    s, mem = settings(), Memory()
    evaluate(s, car(FAR), mem, at(18))
    evaluate(s, car(NEAR), mem, at(18, 2))  # gps alert
    assert evaluate(s, car(AT_HOME, gear="ShiftStateP"), mem, at(18, 5)) == []
    assert evaluate(s, car(AT_HOME, gear=None), mem, at(18, 15)) == []
    assert [a.kind for a in evaluate(s, car(AT_HOME, gear=None), mem, at(18, 20))] == ["parked"]
    assert evaluate(s, car(AT_HOME, gear=None), mem, at(18, 40)) == []


def test_plugging_in_cancels_parked_backup():
    s, mem = settings(), Memory()
    evaluate(s, car(AT_HOME, gear="ShiftStateP"), mem, at(18))
    evaluate(s, car(AT_HOME, gear="ShiftStateP", charge="DetailedChargeStateCharging"), mem, at(18, 5))
    assert evaluate(s, car(AT_HOME, gear="ShiftStateP", charge="DetailedChargeStateCharging"), mem, at(18, 30)) == []


def test_battery_gate():
    s, mem = settings(battery_gate_pct=60), Memory()
    evaluate(s, car(FAR, soc=80), mem, at(18))
    assert evaluate(s, car(NEAR, soc=80), mem, at(18, 5)) == []


def test_low_battery_at_home_once_a_day():
    s = settings(low_battery_enabled=True, low_battery_pct=40, parked_enabled=False)
    mem = Memory()
    assert evaluate(s, car(AT_HOME, gear="ShiftStateP", soc=50), mem, at(18)) == []
    assert [a.kind for a in evaluate(s, car(AT_HOME, gear="ShiftStateP", soc=30), mem, at(18, 1))] == ["low_battery"]
    assert evaluate(s, car(AT_HOME, gear="ShiftStateP", soc=30), mem, at(20)) == []
    nxt = at(18) + timedelta(days=1)
    assert [a.kind for a in evaluate(s, car(AT_HOME, gear="ShiftStateP", soc=30), mem, nxt)] == ["low_battery"]


def test_paused_sends_nothing():
    mem = Memory()
    evaluate(settings(paused=True), car(FAR), mem, at(18))
    assert evaluate(settings(paused=True), car(NEAR), mem, at(18, 5)) == []


def test_car_state_survives_restart(tmp_path, monkeypatch):
    import smarana.store as store

    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    from smarana.engine import Engine

    e = Engine()
    e.apply_field("Gear", "ShiftStateP")
    e.apply_field("DetailedChargeState", "DetailedChargeStateDisconnected")
    e._persist_state()
    restored = Engine()
    assert restored.state.gear == "ShiftStateP"
    assert restored.state.charge_state == "DetailedChargeStateDisconnected"
    assert restored.last_message_at is not None


def test_nav_alert_far_out_does_not_repeat():
    # Highway: 3 min out can be well beyond 1.5x the radius; updates must not re-alert.
    s, mem = settings(), Memory()
    st = car(FAR, dest_lat=HOME["lat"], dest_lon=HOME["lon"], minutes_to_arrival=2.8)
    assert [a.kind for a in evaluate(s, st, mem, at(19))] == ["nav"]
    st.minutes_to_arrival = 2.5
    assert evaluate(s, st, mem, at(19, 1)) == []
    assert evaluate(s, car(NEAR), mem, at(19, 2)) == []


def test_unknown_charge_enum_stays_quiet():
    mem = Memory()
    evaluate(settings(), car(FAR, charge="DetailedChargeStateUnknown"), mem, at(18))
    assert evaluate(settings(), car(NEAR, charge="DetailedChargeStateUnknown"), mem, at(18, 5)) == []


def test_next_drive_home_alerts_again():
    s, mem = settings(), Memory()
    evaluate(s, car(FAR), mem, at(18))
    assert [a.kind for a in evaluate(s, car(NEAR), mem, at(18, 5))] == ["gps"]
    evaluate(s, car(AT_HOME, gear="ShiftStateP"), mem, at(18, 7))
    evaluate(s, car(FAR), mem, at(19))  # left again
    assert [a.kind for a in evaluate(s, car(NEAR), mem, at(20))] == ["gps"]


def test_failed_push_is_retried(tmp_path, monkeypatch):
    import smarana.store as store
    import smarana.engine as engine_mod

    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    store.save_settings(settings())
    sent, fail = [], {"on": True}

    def fake_send(topic, title, message, priority="high"):
        if fail["on"]:
            raise RuntimeError("network down")
        sent.append(title)

    monkeypatch.setattr(engine_mod.notify, "send", fake_send)
    e = engine_mod.Engine()
    e.state = car(FAR)
    e.memory = Memory()
    monkeypatch.setattr(engine_mod, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: at(18))}))
    e.run_rules()
    e.state = car(NEAR)
    e.run_rules()
    assert sent == [] and e.memory.approach_alerted_at is None
    fail["on"] = False
    e.run_rules()
    assert sent == ["Almost home: plug in"]


def test_drive_through_radius_then_back_alerts_again():
    s, mem = settings(), Memory()
    evaluate(s, car(FAR), mem, at(18))
    assert [a.kind for a in evaluate(s, car(NEAR), mem, at(18, 5))] == ["gps"]
    evaluate(s, car(FAR), mem, at(18, 15))  # drove past home without stopping
    assert [a.kind for a in evaluate(s, car(NEAR), mem, at(18, 40))] == ["gps"]


def test_replayed_location_is_not_fresh(tmp_path, monkeypatch):
    import smarana.store as store

    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    from smarana.engine import Engine

    e = Engine()
    e.apply_field("Location", {"latitude": 1.0, "longitude": 2.0}, replayed=True)
    assert e.state.lat == 1.0 and e.state.location_at is None
