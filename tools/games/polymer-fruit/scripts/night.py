# photoresistor from 3V3 to pin 0, 10k from pin 0 to gnd, led on 4 through 220 ohm
# cover it with the hand, or press l in play mode for the lights
from machine import Pin, ADC, PWM
import time

light = ADC(Pin(0), atten=ADC.ATTN_11DB)
led = PWM(Pin(4), freq=1000)

while True:
    volts = light.read_uv() / 1_000_000
    dark = min(1, max(0, (1.8 - volts) / 1.2))
    led.duty_u16(int(dark * dark * 65535))
    print("%.2f V" % volts, "dark" if dark > 0.5 else "bright")
    time.sleep_ms(100)
