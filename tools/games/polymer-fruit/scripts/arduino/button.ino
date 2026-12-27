// button from pin 2 to gnd. every press flips the led on the board
const int button = 2;

bool on = false;
bool before = HIGH;

void setup() {
  Serial.begin(9600);
  pinMode(button, INPUT_PULLUP);
  pinMode(LED_BUILTIN, OUTPUT);
}

void loop() {
  bool now = digitalRead(button);
  if (now == LOW && before == HIGH) {
    on = !on;
    digitalWrite(LED_BUILTIN, on);
    Serial.println(on ? "on" : "off");
  }
  before = now;
  // buttons bounce for a few ms
  delay(10);
}
