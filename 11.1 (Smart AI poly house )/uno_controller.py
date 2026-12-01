"""Send commands from the Raspberry Pi to the Arduino Uno."""
import os
import time
import serial

# Change this if the Uno appears on a different port.
UNO_PORT = os.getenv("UNO_PORT", "/dev/ttyACM1")
BAUD_RATE = 9600


def send_uno_command(command):
    """Send one command and return (success, Arduino response)."""
    allowed = {
        "PUMP_ON", "PUMP_OFF",
        "FAN_ON", "FAN_OFF",
        "ALL_OFF",
    }

    if command not in allowed:
        return False, "Unknown command"

    try:
        with serial.Serial(UNO_PORT, BAUD_RATE, timeout=2) as uno:
            # Give the Uno time to reset after opening the serial port.
            time.sleep(2)
            uno.reset_input_buffer()
            uno.write((command + "\n").encode("utf-8"))
            response = uno.readline().decode(
                "utf-8", errors="replace"
            ).strip()

            if response:
                return True, response
            return False, "No response from Arduino Uno"

    except (serial.SerialException, OSError) as error:
        return False, str(error)
