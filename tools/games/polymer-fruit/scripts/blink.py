# blinks an led on pin 4. put a resistor (220 or so) in series with it
from machine import Pin
import time

led = Pin(4, Pin.OUT)

while True:
    led.toggle()
    print("on" if led.value() else "off")
    time.sleep(0.5)
