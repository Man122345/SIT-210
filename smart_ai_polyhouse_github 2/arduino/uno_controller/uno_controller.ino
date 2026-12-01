// Relay pins
const int PUMP_RELAY = 7;
const int FAN_RELAY = 6;

// This relay board was configured as active-LOW.
const int RELAY_ON = LOW;
const int RELAY_OFF = HIGH;

void setup() {
  // Set OFF level before configuring the pins as outputs.
  digitalWrite(PUMP_RELAY, RELAY_OFF);
  digitalWrite(FAN_RELAY, RELAY_OFF);

  pinMode(PUMP_RELAY, OUTPUT);
  pinMode(FAN_RELAY, OUTPUT);

  Serial.begin(9600);
  Serial.println("UNO_READY");
}

void loop() {
  if (Serial.available() > 0) {
    String command = Serial.readStringUntil('\n');
    command.trim();

    if (command == "PUMP_ON") {
      digitalWrite(PUMP_RELAY, RELAY_ON);
      Serial.println("PUMP_ON_OK");
    }
    else if (command == "PUMP_OFF") {
      digitalWrite(PUMP_RELAY, RELAY_OFF);
      Serial.println("PUMP_OFF_OK");
    }
    else if (command == "FAN_ON") {
      digitalWrite(FAN_RELAY, RELAY_ON);
      Serial.println("FAN_ON_OK");
    }
    else if (command == "FAN_OFF") {
      digitalWrite(FAN_RELAY, RELAY_OFF);
      Serial.println("FAN_OFF_OK");
    }
    else if (command == "ALL_OFF") {
      digitalWrite(PUMP_RELAY, RELAY_OFF);
      digitalWrite(FAN_RELAY, RELAY_OFF);
      Serial.println("ALL_OFF_OK");
    }
    else {
      Serial.println("UNKNOWN_COMMAND");
    }
  }
}
