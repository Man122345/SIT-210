#include <DHT.h>

// Sensor pin connections
#define DHT_PIN 2
#define DHT_TYPE DHT11
#define SOIL_PIN A0
#define PIR_PIN 3
#define FLOAT_PIN 4

DHT dht(DHT_PIN, DHT_TYPE);

void setup() {
  Serial.begin(9600);
  dht.begin();

  pinMode(PIR_PIN, INPUT);
  pinMode(FLOAT_PIN, INPUT_PULLUP);
}

void loop() {
  float temperature = dht.readTemperature();
  float humidity = dht.readHumidity();

  int soilRaw = analogRead(SOIL_PIN);
  int floatState = digitalRead(FLOAT_PIN);
  int motion = digitalRead(PIR_PIN);

  // Send data only when the DHT sensor gives valid readings.
  if (!isnan(temperature) && !isnan(humidity)) {
    Serial.print("SENSOR,");
    Serial.print(temperature, 1);
    Serial.print(",");
    Serial.print(humidity, 1);
    Serial.print(",");
    Serial.print(soilRaw);
    Serial.print(",");
    Serial.print(floatState);
    Serial.print(",");
    Serial.println(motion);
  }

  delay(2000);
}
