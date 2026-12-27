// oled screen: vcc to 5V, gnd to gnd, sda to A4, scl to A5
// talks to it with nothing but Wire, one column at a time
#include <Wire.h>

const byte screen = 0x3C;
float x = 20, y = 20, dx = 2.1, dy = 1.4;
const int r = 7;

const byte start[] PROGMEM = {
  0xAE, 0x20, 0x00, 0x40, 0xA1, 0xA8, 0x3F, 0xC8, 0xD3, 0x00, 0xDA, 0x12,
  0xD5, 0x80, 0xD9, 0xF1, 0xDB, 0x30, 0x81, 0xFF, 0xA4, 0xA6, 0x8D, 0x14, 0xAF,
};

void command(byte c) {
  Wire.beginTransmission(screen);
  Wire.write(0x00);
  Wire.write(c);
  Wire.endTransmission();
}

bool lit(int px, int py) {
  if (px == 0 || px == 127 || py == 0 || py == 63) return true;
  int a = px - x, b = py - y;
  return a * a + b * b < r * r;
}

void draw() {
  command(0x21); command(0); command(127);
  command(0x22); command(0); command(7);
  for (byte page = 0; page < 8; page++) {
    for (byte col = 0; col < 128; col += 16) {
      // Wire fits 32 bytes at a time
      Wire.beginTransmission(screen);
      Wire.write(0x40);
      for (byte i = col; i < col + 16; i++) {
        byte bits = 0;
        for (byte k = 0; k < 8; k++) {
          if (lit(i, page * 8 + k)) bits |= 1 << k;
        }
        Wire.write(bits);
      }
      Wire.endTransmission();
    }
  }
}

void setup() {
  Wire.begin();
  Wire.setClock(400000);
  for (byte i = 0; i < sizeof(start); i++) command(pgm_read_byte(&start[i]));
}

void loop() {
  x += dx;
  y += dy;
  if (x < r + 2 || x > 125 - r) dx = -dx;
  if (y < r + 2 || y > 61 - r) dy = -dy;
  draw();
}
