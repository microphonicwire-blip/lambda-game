# pot between 3V3 and gnd, wiper on pin 0. tops out around 2.8V like the real chip
from machine import Pin, ADC
import time

adc = ADC(Pin(0), atten=ADC.ATTN_11DB)

while True:
    volts = adc.read_uv() / 1_000_000
    print("%.2f V " % volts + "#" * int(volts * 15))
    time.sleep_ms(200)
