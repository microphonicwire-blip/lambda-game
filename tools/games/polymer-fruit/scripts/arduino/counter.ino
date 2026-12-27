// 74hc595 counting in binary: SER to 11, SRCLK to 13, RCLK to 10
// OE and gnd to gnd, SRCLR and vcc to 5V, leds on QA to QH through 470 ohm
#include <SPI.h>

const int latch = 10;
byte n = 0;

void setup() {
  pinMode(latch, OUTPUT);
  SPI.begin();
}

void loop() {
  digitalWrite(latch, LOW);
  SPI.transfer(n++);
  digitalWrite(latch, HIGH);
  delay(120);
}
