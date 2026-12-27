# rgb led: long leg to GND, red 4, green 5, blue 6, each through 220 ohm
from machine import Pin, PWM
import time, math

leds = [PWM(Pin(p), freq=1000) for p in (4, 5, 6)]
t = 0

while True:
    for i, led in enumerate(leds):
        wave = max(0, math.sin(t + i * 2.094))
        led.duty_u16(int(wave * wave * 65535))
    t += 0.03
    time.sleep_ms(15)
