# 0.96" oled: vcc to 3V3, gnd to GND, sda on 8, scl on 9
from machine import Pin, I2C
import ssd1306, time, math

i2c = I2C(0, scl=Pin(9), sda=Pin(8), freq=400_000)
print("found:", [hex(a) for a in i2c.scan()])
oled = ssd1306.SSD1306_I2C(128, 64, i2c)

t = 0
while True:
    oled.fill(0)
    oled.text("polymer fruit", 12, 2)
    oled.hline(0, 13, 128, 1)
    # a cube spinning around
    pts = []
    for i in range(8):
        x, y, z = (i & 1) * 2 - 1, (i >> 1 & 1) * 2 - 1, (i >> 2) * 2 - 1
        s, c = math.sin(t), math.cos(t)
        x, z = x * c - z * s, x * s + z * c
        s, c = math.sin(t * 0.7), math.cos(t * 0.7)
        y, z = y * c - z * s, y * s + z * c
        k = 44 / (z + 4)
        pts.append((int(64 + x * k), int(39 + y * k)))
    for a in range(8):
        for b in (1, 2, 4):
            if not a & b:
                oled.line(*pts[a], *pts[a | b], 1)
    oled.show()
    t += 0.12
