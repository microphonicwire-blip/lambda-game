# ultrasonic sensor: vcc to 5V, gnd to GND, trig to pin 3
# echo comes out at 5V, so 1k from echo to pin 2, then 2k from pin 2 to gnd
from machine import Pin, time_pulse_us
import time

trig = Pin(3, Pin.OUT, value=0)
echo = Pin(2, Pin.IN)

while True:
    trig.on()
    time.sleep_us(10)
    trig.off()
    us = time_pulse_us(echo, 1, 30_000)
    if us < 0:
        print("nothing there")
    else:
        # 343 m/s, there and back
        cm = us * 0.0343 / 2
        print("%5.1f cm " % cm + "#" * int(cm))
    time.sleep_ms(100)
