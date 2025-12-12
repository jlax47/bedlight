#!/usr/bin/env python3
import json
import os
import time
from datetime import datetime, time as dtime, timedelta

from flask import Flask, request, redirect, render_template_string, url_for
from gpiozero import LED, Device
from gpiozero.pins.lgpio import LGPIOFactory

# Use lgpio (BCM numbering)
Device.pin_factory = LGPIOFactory()

# BCM pin mapping (physical pins 11/12/13 are BCM 17/18/27)
PINS = {"red": 17, "yellow": 18, "green": 27}

CONFIG_PATH = "/etc/bedlight/config.json"
OFF_AFTER = dtime(12, 0)  # hard rule: off after noon

DEFAULT_CONFIG = {
    "start_at": "05:00",       # NEW: stay off until this time
    "red_until": "07:00",
    "yellow_until": "08:30",
    "green_until": "11:00",
    "enabled": True,

    # NEW: manual override
    # override_state: "auto" | "off" | "red" | "yellow" | "green"
    "override_state": "auto",
    # override_until: ISO timestamp string or "" for none
    "override_until": "",
}

app = Flask(__name__)

PAGE = """
<!doctype html>
<html>
<head>
  <meta name="viewport" content="width=device-width, initial-scale=1"/>
  <title>Bed Traffic Light</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 760px; margin: 24px auto; padding: 0 16px; }
    .card { border: 1px solid #ddd; border-radius: 14px; padding: 14px; margin-top: 14px; }
    .row { display: flex; gap: 12px; align-items: center; margin: 10px 0; flex-wrap: wrap; }
    label { width: 160px; }
    input[type="time"] { font-size: 16px; padding: 6px; }
    button { padding: 10px 14px; font-size: 16px; border-radius: 12px; border: 1px solid #ccc; background: #f7f7f7; cursor: pointer; }
    button.primary { border-color: #999; background: #eee; font-weight: 600; }
    .status { font-weight: 700; }
    .btns button { min-width: 110px; }
    .muted { color: #555; }
  </style>
</head>
<body>
  <h1>Bed Traffic Light</h1>

  <div class="card">
    <div>Current time: <span class="status">{{ now }}</span></div>
    <div>Current state: <span class="status">{{ state }}</span></div>
    <div class="muted">Rules: off before <b>{{ cfg.start_at }}</b>, and off after <b>12:00</b></div>
    <div class="muted">
      Override: <b>{{ cfg.override_state }}</b>
      {% if cfg.override_until %}(until {{ cfg.override_until }}){% endif %}
    </div>
  </div>

  <div class="card">
    <h2 style="margin-top: 0;">Manual override</h2>
    <div class="row btns">
      <form method="POST" action="{{ url_for('override', state='red') }}"><button class="primary">RED</button></form>
      <form method="POST" action="{{ url_for('override', state='yellow') }}"><button class="primary">YELLOW</button></form>
      <form method="POST" action="{{ url_for('override', state='green') }}"><button class="primary">GREEN</button></form>
      <form method="POST" action="{{ url_for('override', state='off') }}"><button>OFF</button></form>
      <form method="POST" action="{{ url_for('override', state='auto') }}"><button>AUTO</button></form>
    </div>

    <form method="POST" action="{{ url_for('override_timed') }}" class="row">
      <label>Timed override</label>
      <select name="state" style="font-size:16px; padding:6px;">
        <option value="red">red</option>
        <option value="yellow">yellow</option>
        <option value="green">green</option>
        <option value="off">off</option>
      </select>
      <input type="number" name="minutes" min="1" max="720" value="30" style="font-size:16px; padding:6px; width:110px;">
      <span>minutes</span>
      <button type="submit">Apply</button>
    </form>
  </div>

  <form method="POST" class="card">
    <h2 style="margin-top: 0;">Schedule</h2>

    <div class="row">
      <label>Start lighting at</label>
      <input type="time" name="start_at" value="{{ cfg.start_at }}" required>
      <span class="muted">(off before this)</span>
    </div>

    <div class="row">
      <label>Red until</label>
      <input type="time" name="red_until" value="{{ cfg.red_until }}" required>
      <span class="muted">(go back to bed)</span>
    </div>

    <div class="row">
      <label>Yellow until</label>
      <input type="time" name="yellow_until" value="{{ cfg.yellow_until }}" required>
      <span class="muted">(play quietly)</span>
    </div>

    <div class="row">
      <label>Green until</label>
      <input type="time" name="green_until" value="{{ cfg.green_until }}" required>
      <span class="muted">(ok to come out)</span>
    </div>

    <div class="row">
      <label>Enabled</label>
      <input type="checkbox" name="enabled" {% if cfg.enabled %}checked{% endif %}>
    </div>

    <button type="submit">Save schedule</button>
  </form>
</body>
</html>
"""

def load_config():
    if not os.path.exists(CONFIG_PATH):
        save_config(dict(DEFAULT_CONFIG))
        return dict(DEFAULT_CONFIG)
    with open(CONFIG_PATH, "r") as f:
        cfg = json.load(f)
    for k, v in DEFAULT_CONFIG.items():
        cfg.setdefault(k, v)
    return cfg

def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)

def parse_hhmm(s: str) -> dtime:
    hh, mm = s.strip().split(":")
    return dtime(int(hh), int(mm))

def parse_iso(s: str):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except Exception:
        return None

def compute_state(cfg, now_dt: datetime) -> str:
    now_t = now_dt.time()

    if not cfg.get("enabled", True):
        return "off"
    if now_t >= OFF_AFTER:
        return "off"

    # Manual override handling
    override_state = cfg.get("override_state", "auto")
    override_until = parse_iso(cfg.get("override_until", ""))

    if override_state != "auto":
        if override_until and now_dt >= override_until:
            # override expired -> revert to auto
            cfg["override_state"] = "auto"
            cfg["override_until"] = ""
            save_config(cfg)
        else:
            return override_state  # red/yellow/green/off

    start_at = parse_hhmm(cfg["start_at"])
    if now_t < start_at:
        return "off"

    red_until = parse_hhmm(cfg["red_until"])
    yellow_until = parse_hhmm(cfg["yellow_until"])
    green_until = parse_hhmm(cfg["green_until"])

    # Guardrail: must be ordered and must not start after noon
    if not (start_at <= red_until <= yellow_until <= green_until):
        return "off"

    if now_t < red_until:
        return "red"
    if now_t < yellow_until:
        return "yellow"
    if now_t < green_until:
        return "green"
    return "off"

# GPIO setup
leds = {name: LED(pin) for name, pin in PINS.items()}
_last_state = None

def apply_state(state: str):
    for led in leds.values():
        led.off()
    if state in leds:
        leds[state].on()

def controller_loop():
    global _last_state
    while True:
        cfg = load_config()
        state = compute_state(cfg, datetime.now())
        if state != _last_state:
            apply_state(state)
            _last_state = state
        time.sleep(2)

@app.route("/", methods=["GET", "POST"])
def index():
    cfg = load_config()
    if request.method == "POST":
        cfg["start_at"] = request.form["start_at"]
        cfg["red_until"] = request.form["red_until"]
        cfg["yellow_until"] = request.form["yellow_until"]
        cfg["green_until"] = request.form["green_until"]
        cfg["enabled"] = ("enabled" in request.form)
        save_config(cfg)
        return redirect("/")

    now = datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")
    state = compute_state(cfg, datetime.now())
    return render_template_string(PAGE, cfg=cfg, now=now, state=state)

@app.post("/override/<state>")
def override(state):
    cfg = load_config()
    if state not in ("auto", "off", "red", "yellow", "green"):
        return ("bad state", 400)
    cfg["override_state"] = state
    cfg["override_until"] = ""
    save_config(cfg)
    return redirect("/")

@app.post("/override_timed")
def override_timed():
    cfg = load_config()
    state = request.form.get("state", "off")
    minutes = int(request.form.get("minutes", "30"))
    if state not in ("off", "red", "yellow", "green"):
        return ("bad state", 400)
    minutes = max(1, min(minutes, 720))
    until = datetime.now() + timedelta(minutes=minutes)
    cfg["override_state"] = state
    cfg["override_until"] = until.isoformat(timespec="seconds")
    save_config(cfg)
    return redirect("/")

if __name__ == "__main__":
    import threading
    threading.Thread(target=controller_loop, daemon=True).start()
    app.run(host="0.0.0.0", port=80)

