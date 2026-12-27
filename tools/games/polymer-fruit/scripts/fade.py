# breathes an led on pin 4 with pwm
from machine import Pin, PWM
import math, time

led = PWM(Pin(4), freq=1000)
t = 0

while True:
    led.duty_u16(int((math.sin(t) + 1) * 32767))
    t += 0.05
    time.sleep_ms(10)
