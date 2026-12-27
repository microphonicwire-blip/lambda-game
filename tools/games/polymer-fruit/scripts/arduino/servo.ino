// servo: brown to gnd, red to 5V, orange to pin 6
// no library, a servo only wants a 0.5 to 2.4 ms pulse every 20 ms
const int servo = 6;

void point(int deg, int ms) {
  for (int t = 0; t < ms; t += 20) {
    int us = map(deg, 0, 180, 500, 2400);
    digitalWrite(servo, HIGH);
    delayMicroseconds(us);
    digitalWrite(servo, LOW);
    delay(20 - us / 1000);
  }
}

void setup() {
  pinMode(servo, OUTPUT);
}

void loop() {
  point(0, 700);
  point(90, 700);
  point(180, 700);
  point(90, 700);
}
