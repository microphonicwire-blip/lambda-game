// pot between 5V and gnd, wiper on A0
void setup() {
  Serial.begin(9600);
}

void loop() {
  float volts = analogRead(A0) * 5.0 / 1023;
  Serial.print(volts);
  Serial.print(" V ");
  for (int i = 0; i < volts * 10; i++) {
    Serial.print('#');
  }
  Serial.println();
  delay(200);
}
