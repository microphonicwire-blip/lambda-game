# button between pin 5 and gnd, led on pin 4. the pull up is inside the chip
from machine import Pin
import time

button = Pin(5, Pin.IN, Pin.PULL_UP)
led = Pin(4, Pin.OUT)
presses = 0
was = 1

while True:
    now = button.value()
    if was and not now:
        presses += 1
        led.toggle()
        print("press", presses)
    was = now
    time.sleep_ms(10)
