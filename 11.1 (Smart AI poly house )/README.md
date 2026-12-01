# Smart AI-Based Polyhouse

A Raspberry Pi and Arduino based polyhouse monitoring and control project.

## Project overview

- Arduino Nano 33 IoT reads temperature, humidity, soil moisture, tank float switch and motion.
- Raspberry Pi receives sensor data over USB serial.
- Flask provides a browser dashboard on port `5001`.
- SQLite stores sensor readings and equipment events.
- Arduino Uno receives commands from the Raspberry Pi and controls pump and fan relays.
- The current live AUTO mode uses threshold rules. The separately trained machine-learning models are not connected to the live control loop in this version.

## Hardware pin connections

### Arduino Nano 33 IoT

| Component | Pin |
|---|---|
| DHT11 data | D2 |
| Soil sensor analog output | A0 |
| PIR output | D3 |
| Float switch | D4 and GND |

The float switch is configured with `INPUT_PULLUP`. In this project, `1` means tank FULL and `0` means tank EMPTY.

**Important:** Nano 33 IoT pins are 3.3 V logic and are not 5 V tolerant. Check sensor output voltage before connecting.

### Arduino Uno R3

| Relay | Uno pin |
|---|---|
| Pump relay input | D7 |
| Fan relay input | D6 |

The sketch uses active-LOW relay logic, matching the configuration that was reported working on the project hardware. Relay boards vary: test with motors disconnected and confirm the relay's real ON/OFF state before connecting loads.

## Software

- Python 3
- Flask
- pyserial
- SQLite
- Arduino IDE
- DHT sensor library compatible with `DHT.h`

## Install on Raspberry Pi

Copy the project folder to the Raspberry Pi, then run:

```bash
cd ~/polyhouse
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Upload `arduino/nano_sensor/nano_sensor.ino` to the Nano and
`arduino/uno_controller/uno_controller.ino` to the Uno.

Check the serial device names:

```bash
ls -l /dev/ttyACM* /dev/ttyUSB* 2>/dev/null
```

The example configuration expects Nano at `/dev/ttyACM0` and Uno at
`/dev/ttyACM1`. Your device names may be different.

If the Uno is on another port, set `UNO_PORT` before starting the app:

```bash
export UNO_PORT=/dev/ttyUSB0
```

Change `NANO_PORT` near the top of `app.py` if the Nano uses a different port.

Start the dashboard:

```bash
python app.py
```

Open this address from a device on the same network:

```text
http://raspberrypi.local:5001
```

## Automatic control rules

- Pump ON when soil moisture is below 20%.
- Pump OFF when soil moisture is above 25%.
- Between 20% and 25%, keep the previous pump state.
- Fan ON when humidity is above 50%.
- Fan OFF when humidity is below 45%.
- Between 45% and 50%, keep the previous fan state.
- Pump is blocked when the tank is empty or sensor data is missing/stale.
- If sensor readings stop while equipment is running, the watchdog requests ALL_OFF.

## Soil moisture calibration

The code currently uses the project's calibration readings:

- Dry raw reading: 540
- Wet raw reading: 409

The percentage is an estimated, calibrated percentage, not a laboratory measurement of volumetric water content. Recalibrate if the sensor, soil, placement or supply voltage changes.

## Database

The app creates `polyhouse.db` automatically with:

- `sensor_readings`
- `equipment_events`

The database is runtime data and is excluded from Git by `.gitignore`.

## Machine-learning files and dataset

The project discussion referenced `cucumber_data.csv`,
`irrigation_model.joblib` and `ventilation_model.joblib`.
Those original files are not included in this source bundle because the actual
dataset and trained model files were not available when this repository package
was prepared. Add your own project copies only after checking that you have
permission to share them and that they contain no private information.

The current `app.py` does not load those Joblib models; AUTO mode uses the
threshold rules listed above. Do not describe the live AUTO mode as ML-driven
unless you later integrate and test the model predictions.

## Safety

Test relay logic with motors disconnected first. Use suitable driver/relay
hardware, correct power supplies, fuses and electrical isolation. Never work
on mains wiring while powered. Do not leave an experimental pump unattended.
