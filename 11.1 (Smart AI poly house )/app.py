from flask import Flask, jsonify, render_template_string, request
import serial
import sqlite3
import threading
import time
from datetime import datetime
from uno_controller import send_uno_command

app = Flask(__name__)

NANO_PORT = "/dev/ttyACM0"
BAUD = 9600
DB_NAME = "polyhouse.db"

# Confirmed float switch: 1 = full, 0 = empty.
FLOAT_STATE_CONFIRMED = True
FLOAT_EMPTY_STATE = 0

# User-confirmed soil calibration.
SOIL_DRY_RAW = 540
SOIL_WET_RAW = 409

# Automatic thresholds with hysteresis.
PUMP_ON_BELOW = 20.0
PUMP_OFF_ABOVE = 25.0
FAN_ON_ABOVE_HUMIDITY = 50.0
FAN_OFF_BELOW_HUMIDITY = 45.0
SENSOR_STALE_SECONDS = 10

sensors = {
    "temperature_c": None,
    "humidity_pct": None,
    "soil_raw": None,
    "soil_moisture_pct": None,
    "float_state": None,
    "motion": None,
    "last_update": "Waiting for Nano",
}
controls = {
    "mode": "MANUAL",
    "pump": False,
    "fan": False,
    "status": "Starting",
    "alerts": ["Startup: pump and fan are OFF."],
}
sensor_lock = threading.Lock()
last_sensor_monotonic = None


# DATABASE
def initialize_database():
    with sqlite3.connect(DB_NAME) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT, temperature REAL, humidity REAL,
                soil_raw INTEGER, float_state INTEGER, motion INTEGER
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS equipment_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT, device TEXT, command TEXT, result TEXT
            )
        """)


def save_reading(data):
    with sqlite3.connect(DB_NAME) as conn:
        conn.execute("""
            INSERT INTO sensor_readings
            (timestamp, temperature, humidity, soil_raw, float_state, motion)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().isoformat(timespec="seconds"),
            data["temperature_c"], data["humidity_pct"], data["soil_raw"],
            data["float_state"], data["motion"],
        ))


def save_event(device, command, result):
    with sqlite3.connect(DB_NAME) as conn:
        conn.execute("""
            INSERT INTO equipment_events (timestamp, device, command, result)
            VALUES (?, ?, ?, ?)
        """, (
            datetime.now().isoformat(timespec="seconds"),
            device, command, str(result),
        ))


# SOIL CALIBRATION
def soil_percentage(raw):
    denominator = SOIL_WET_RAW - SOIL_DRY_RAW
    if denominator == 0:
        return None
    percent = ((raw - SOIL_DRY_RAW) / denominator) * 100.0
    return round(max(0.0, min(100.0, percent)), 1)


# SAFETY AND RELAY COMMANDS
def pump_safety_check():
    with sensor_lock:
        current_float = sensors["float_state"]
        last_seen = last_sensor_monotonic

    if not FLOAT_STATE_CONFIRMED:
        return False, "Pump blocked: float-switch state is not confirmed."
    if current_float is None:
        return False, "Pump blocked: no float-switch reading."
    if last_seen is None or time.monotonic() - last_seen > SENSOR_STALE_SECONDS:
        return False, "Pump blocked: sensor reading is stale."
    if current_float == FLOAT_EMPTY_STATE:
        return False, "Pump blocked: water tank is empty."
    return True, "Water-level safety check passed."


def send_device_command(device, value, source):
    if device == "pump" and value:
        safe, reason = pump_safety_check()
        if not safe:
            return False, reason

    if device == "pump":
        command = "PUMP_ON" if value else "PUMP_OFF"
    else:
        command = "FAN_ON" if value else "FAN_OFF"

    success, result = send_uno_command(command)
    if not success:
        with sensor_lock:
            controls["alerts"] = [f"{device.title()} command failed: {result}"]
        return False, f"Uno command failed: {result}"

    with sensor_lock:
        controls[device] = value
        controls["alerts"] = []
    save_event(device, command, f"{source}: {result}")
    return True, result


def all_devices_off(reason):
    success, result = send_uno_command("ALL_OFF")
    with sensor_lock:
        controls["pump"] = False
        controls["fan"] = False
        controls["alerts"] = [reason] if reason else []
    save_event("both", "ALL_OFF", result if success else f"FAILED: {result}")
    return success, result


# AUTOMATIC CONTROL
def apply_automatic_rules():
    with sensor_lock:
        if controls["mode"] != "AUTO":
            return
        humidity = sensors["humidity_pct"]
        soil = sensors["soil_moisture_pct"]
        current_pump = controls["pump"]
        current_fan = controls["fan"]
        float_state = sensors["float_state"]
        last_seen = last_sensor_monotonic

    if last_seen is None or time.monotonic() - last_seen > SENSOR_STALE_SECONDS:
        all_devices_off("Safety stop: sensor readings are stale.")
        return
    if soil is None or humidity is None:
        all_devices_off("Safety stop: sensor readings are incomplete.")
        return

    # Pump: ON below 20%, OFF above 25%; empty tank overrides.
    desired_pump = current_pump
    if soil < PUMP_ON_BELOW:
        desired_pump = True
    elif soil > PUMP_OFF_ABOVE:
        desired_pump = False
    if float_state == FLOAT_EMPTY_STATE:
        desired_pump = False

    # Fan: ON above 50% RH, OFF below 45%.
    desired_fan = current_fan
    if humidity > FAN_ON_ABOVE_HUMIDITY:
        desired_fan = True
    elif humidity < FAN_OFF_BELOW_HUMIDITY:
        desired_fan = False

    if desired_pump != current_pump:
        ok, result = send_device_command("pump", desired_pump, "AUTO")
        if not ok:
            with sensor_lock:
                controls["alerts"] = [result]

    if desired_fan != current_fan:
        ok, result = send_device_command("fan", desired_fan, "AUTO")
        if not ok:
            with sensor_lock:
                controls["alerts"] = [result]

    with sensor_lock:
        controls["status"] = "Automatic control active"


# NANO SENSOR READER
def nano_reader():
    global last_sensor_monotonic
    while True:
        try:
            print("Connecting to Nano:", NANO_PORT)
            with serial.Serial(NANO_PORT, BAUD, timeout=2) as nano:
                time.sleep(2)
                nano.reset_input_buffer()
                print("Nano connected.")
                while True:
                    line = nano.readline().decode(
                        "utf-8", errors="replace"
                    ).strip()
                    if not line:
                        continue
                    parts = line.split(",")
                    if len(parts) != 6 or parts[0] != "SENSOR":
                        continue
                    try:
                        data = {
                            "temperature_c": float(parts[1]),
                            "humidity_pct": float(parts[2]),
                            "soil_raw": int(parts[3]),
                            "float_state": int(parts[4]),
                            "motion": int(parts[5]),
                        }
                        if not -10 <= data["temperature_c"] <= 60:
                            continue
                        if not 0 <= data["humidity_pct"] <= 100:
                            continue
                        if not 0 <= data["soil_raw"] <= 1023:
                            continue
                        if data["float_state"] not in (0, 1):
                            continue
                        if data["motion"] not in (0, 1):
                            continue

                        data["soil_moisture_pct"] = soil_percentage(data["soil_raw"])
                        data["last_update"] = datetime.now().strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                        with sensor_lock:
                            sensors.update(data)
                            controls["status"] = "Sensors connected"
                            last_sensor_monotonic = time.monotonic()
                        save_reading(data)
                        print(
                            f"Temp: {data['temperature_c']:.1f} C | "
                            f"Humidity: {data['humidity_pct']:.1f}% | "
                            f"Soil: {data['soil_moisture_pct']:.1f}% "
                            f"(raw {data['soil_raw']}) | "
                            f"Float: {data['float_state']} | Motion: {data['motion']}"
                        )
                        apply_automatic_rules()
                    except (ValueError, IndexError) as error:
                        print("Invalid Nano data:", error)
        except (serial.SerialException, OSError) as error:
            print("Nano connection error:", error)
            all_devices_off("Safety stop: Nano disconnected.")
            with sensor_lock:
                controls["status"] = "Nano disconnected"
            time.sleep(5)


# TURN EQUIPMENT OFF IF SENSOR DATA STOPS ARRIVING
def safety_watchdog():
    while True:
        time.sleep(2)
        with sensor_lock:
            last_seen = last_sensor_monotonic
            running = controls["pump"] or controls["fan"]
        if running and (
            last_seen is None
            or time.monotonic() - last_seen > SENSOR_STALE_SECONDS
        ):
            all_devices_off("Safety stop: sensor readings are stale.")
            with sensor_lock:
                controls["status"] = "Waiting for fresh sensor readings"


# DASHBOARD
HTML = """
<!DOCTYPE html>
<html>
<head>
<title>Smart AI-Based Polyhouse</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{font-family:Arial,sans-serif;background:#eef4ef;margin:0;padding:18px;color:#24352a}
.container{max-width:1000px;margin:auto}
header{background:#176b45;color:white;padding:22px;text-align:center;border-radius:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin-top:16px}
.card{background:white;padding:18px;border-radius:12px;box-shadow:0 2px 8px #0001;margin-top:16px}
.value{font-size:28px;font-weight:bold;margin-top:8px}
button{padding:11px 16px;margin:5px;border:0;border-radius:7px;cursor:pointer;color:white;background:#176b45}
button.off{background:#a83232}
button:disabled{background:#999;cursor:not-allowed}
.small{color:#667;font-size:13px}
.status{margin-top:12px;font-weight:bold}
</style>
</head>
<body>
<div class="container">
<header><h1>Smart AI-Based Polyhouse</h1><p>Live Sensor Monitoring and Device Control</p></header>
<div class="card"><h2>Connection Status</h2><div id="connection">Connecting...</div><div id="lastUpdate" class="small"></div></div>
<div class="grid">
<div class="card"><h3>Temperature</h3><div class="value" id="temperature">--</div> °C</div>
<div class="card"><h3>Air Humidity</h3><div class="value" id="humidity">--</div> %</div>
<div class="card"><h3>Soil Moisture</h3><div class="value" id="soil">--</div><div class="small" id="soilRaw">Raw: --</div></div>
<div class="card"><h3>Water Tank</h3><div class="value" id="water">--</div><div class="small">1 = Full, 0 = Empty</div></div>
<div class="card"><h3>Motion</h3><div class="value" id="motion">--</div></div>
</div>
<div class="card">
<h2>Equipment Control</h2>
<p>Operating mode: <strong id="mode">MANUAL</strong></p>
<button onclick="setMode('AUTO')">Automatic Mode</button>
<button class="off" onclick="setMode('MANUAL')">Manual Mode</button>
<p class="small">AUTO: soil below 20% starts pump; above 25% stops it.
Humidity above 50% starts fan; below 45% stops it.</p>
<h3>Pump: <span id="pumpStatus">OFF</span></h3>
<button onclick="control('pump',true)" id="pumpOn">Pump ON</button>
<button class="off" onclick="control('pump',false)" id="pumpOff">Pump OFF</button>
<h3>Fan: <span id="fanStatus">OFF</span></h3>
<button onclick="control('fan',true)" id="fanOn">Fan ON</button>
<button class="off" onclick="control('fan',false)" id="fanOff">Fan OFF</button>
<div id="controlMessage" class="status"></div>
</div>
<div class="card"><h2>System Information</h2><p id="systemStatus">Waiting...</p>
<p class="small">Pump is blocked if the tank is empty or the float reading is missing/stale.</p></div>
</div>
<script>
async function updateDashboard(){
 try{
  const response=await fetch('/api/state'); const data=await response.json();
  const s=data.sensors,c=data.controls;
  document.getElementById('temperature').textContent=s.temperature_c==null?'--':Number(s.temperature_c).toFixed(1);
  document.getElementById('humidity').textContent=s.humidity_pct==null?'--':Number(s.humidity_pct).toFixed(1);
  document.getElementById('soil').textContent=s.soil_moisture_pct==null?'--':Number(s.soil_moisture_pct).toFixed(1)+'%';
  document.getElementById('soilRaw').textContent='Raw: '+(s.soil_raw??'--');
  document.getElementById('water').textContent=s.float_state===1?'FULL':(s.float_state===0?'EMPTY':'--');
  document.getElementById('motion').textContent=s.motion==null?'--':(s.motion===1?'Detected':'Not detected');
  document.getElementById('pumpStatus').textContent=c.pump?'ON':'OFF';
  document.getElementById('fanStatus').textContent=c.fan?'ON':'OFF';
  document.getElementById('mode').textContent=c.mode;
  document.getElementById('connection').textContent=c.status;
  document.getElementById('lastUpdate').textContent='Last update: '+s.last_update;
  document.getElementById('systemStatus').textContent=(c.alerts||[]).join(' ')||'System ready';
  const manual=c.mode==='MANUAL';
  document.getElementById('pumpOn').disabled=!manual||s.float_state!==1;
  document.getElementById('pumpOff').disabled=!manual;
  document.getElementById('fanOn').disabled=!manual;
  document.getElementById('fanOff').disabled=!manual;
 }catch(e){document.getElementById('connection').textContent='Dashboard connection error';}
}
async function setMode(mode){
 const message=document.getElementById('controlMessage');
 try{
  message.textContent='Changing mode...';
  const response=await fetch('/api/mode',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode})});
  const result=await response.json(); message.textContent=response.ok?result.message:result.error;
  await updateDashboard();
 }catch(e){message.textContent='Unable to contact Raspberry Pi.';}
}
async function control(device,value){
 const message=document.getElementById('controlMessage');
 try{
  message.textContent='Sending command...';
  const response=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({device,value})});
  const result=await response.json();
  if(!response.ok){message.textContent=result.error;return;}
  message.textContent=device+' command confirmed by Uno: '+result.uno_response;
  await updateDashboard();
 }catch(e){message.textContent='Unable to contact Raspberry Pi.';}
}
updateDashboard(); setInterval(updateDashboard,2000);
</script>
</body>
</html>
"""


# FLASK ROUTES
@app.route("/")
def home():
    return render_template_string(HTML)


@app.route("/api/state")
def get_state():
    with sensor_lock:
        sensor_copy = dict(sensors)
        control_copy = dict(controls)
    return jsonify({
        "sensors": sensor_copy,
        "controls": control_copy,
        "float_state_confirmed": FLOAT_STATE_CONFIRMED,
    })


@app.route("/api/mode", methods=["POST"])
def change_mode():
    data = request.get_json(silent=True) or {}
    mode = data.get("mode")
    if mode not in ("AUTO", "MANUAL"):
        return jsonify({"error": "Mode must be AUTO or MANUAL."}), 400

    # Start each mode change from a known safe OFF state.
    success, result = all_devices_off(f"Mode changed to {mode}; devices set OFF.")
    if not success:
        return jsonify({"error": f"Could not switch devices OFF: {result}"}), 503

    with sensor_lock:
        controls["mode"] = mode
        controls["status"] = f"{mode} mode active"
        controls["alerts"] = []
    return jsonify({
        "success": True,
        "mode": mode,
        "message": f"{mode} mode selected. Pump and fan are OFF.",
    })


@app.route("/api/control", methods=["POST"])
def manual_control():
    data = request.get_json(silent=True) or {}
    device = data.get("device")
    value = data.get("value")
    if device not in ("pump", "fan"):
        return jsonify({"error": "Invalid device."}), 400
    if not isinstance(value, bool):
        return jsonify({"error": "Invalid control value."}), 400

    with sensor_lock:
        mode = controls["mode"]
    if mode != "MANUAL":
        return jsonify({
            "error": "Select MANUAL mode before using the manual ON/OFF buttons."
        }), 403

    success, result = send_device_command(device, value, "MANUAL")
    if not success:
        status = 403 if device == "pump" else 503
        return jsonify({"error": result}), status

    return jsonify({
        "success": True,
        "device": device,
        "status": value,
        "uno_response": result,
    })


# START APPLICATION
if __name__ == "__main__":
    initialize_database()

    # Ensure both relays are OFF before starting the web server.
    ok, response = all_devices_off("Startup safety: pump and fan are OFF.")
    print("Startup ALL_OFF:", response)

    threading.Thread(target=nano_reader, daemon=True).start()
    threading.Thread(target=safety_watchdog, daemon=True).start()

    app.run(host="0.0.0.0", port=5001, debug=False, use_reloader=False)
