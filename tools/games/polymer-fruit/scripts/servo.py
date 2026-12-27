# servo: brown to GND, red to 5V, orange to pin 6
from machine import Pin, PWM
import time

servo = PWM(Pin(6), freq=50)

def point(deg):
    # 0.5 ms is one end, 2.4 ms is the other
    servo.duty_ns(500_000 + deg * 1_900_000 // 180)

while True:
    for deg in (0, 90, 180, 90):
        point(deg)
        time.sleep_ms(600)
