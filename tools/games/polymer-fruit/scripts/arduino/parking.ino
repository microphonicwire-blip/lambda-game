// parking sensor. same wires as distance, plus an active buzzer from pin 8 to gnd
// the closer the hand, the faster it beeps
const int trig = 9;
const int echo = 10;
const int buzzer = 8;

float distance() {
  digitalWrite(trig, HIGH);
  delayMicroseconds(10);
  digitalWrite(trig, LOW);
  unsigned long us = pulseIn(echo, HIGH, 30000);
  return us ? us * 0.0343 / 2 : 999;
}

void setup() {
  pinMode(trig, OUTPUT);
  pinMode(echo, INPUT);
  pinMode(buzzer, OUTPUT);
}

void loop() {
  float cm = distance();
  if (cm < 25) {
    digitalWrite(buzzer, HIGH);
    delay(40);
    // stays on when its really close
    if (cm > 4) digitalWrite(buzzer, LOW);
    delay(cm * 15);
  } else {
    digitalWrite(buzzer, LOW);
    delay(60);
  }
}
