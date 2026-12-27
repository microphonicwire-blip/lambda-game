// ultrasonic sensor: vcc to 5V, gnd to gnd, trig to 9, echo to 10
// everything here runs on 5V, so no divider like on the esp32
const int trig = 9;
const int echo = 10;

void setup() {
  Serial.begin(9600);
  pinMode(trig, OUTPUT);
  pinMode(echo, INPUT);
}

void loop() {
  digitalWrite(trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(trig, LOW);
  unsigned long us = pulseIn(echo, HIGH, 30000);
  if (us == 0) {
    Serial.println("nothing there");
  } else {
    // 343 m/s, there and back
    Serial.print(us * 0.0343 / 2);
    Serial.println(" cm");
  }
  delay(100);
}
