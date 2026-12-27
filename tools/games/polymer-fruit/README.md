# polymer fruit

3d breadboard simulator. rust + bevy 0.20, everything on screen and every sound is generated in code.

```
cargo run --release
```

first build takes a while (bevy is big), after that its seconds. on linux you need `libasound2-dev libudev-dev libwayland-dev libxkbcommon-dev pkg-config`.

## controls

| | |
|---|---|
| click a part, click the board | place it (dragging works too) |
| shift click | place it and grab another |
| r | rotate, or change a wires route |
| q / e | bend a held resistors or diodes legs closer or wider |
| type a number | set the value of a resistor, cap or display, while holding it or pointing at it. `4.7k`, `22p`, `100u` |
| wheel over the tray, or drag the belt | move the conveyor |
| click a placed part | pick it back up |
| right click a resistor, cap or pot | slider and text box for its value |
| grab or right click a buzzer | switch between active and passive |
| shift click one in the tray | grab it with the last value you picked |
| f | search the tray, enter grabs it |
| c | copy the part under the mouse |
| x or del | throw it away |
| ctrl z / ctrl y | undo, redo |
| esc / right click | cancel |
| wheel, middle drag, h | zoom, pan, reset the view |
| drag or scroll a supply knob | volts and amps, shift for fine |
| tab / space | edit and play |
| , and . | slow time down to 1/10000, or up to 2x |
| f1 | settings (graphics, volume) and all the keys |
| saves, top left | back to the menu |

in play mode hold buttons, click slide switches, twist pots, and point at any hole to read its voltage. every hole its connected to lights up, through wires too. grab the glove to wave it at the ultrasonic sensor, l turns the lights off for the photoresistor.

## oscilloscope

drag its two probes into any hole and press play. knobs are volts per square for both channels, time and trigger, `auto` picks settings that fit. click its screen for a big picture in the corner. the probes are 10 MΩ to the black lead like real ones, so they load very high impedance circuits a tiny bit.

## boards and the laptop

put an esp32-c3 or an arduino nano across the middle gap, drag a usb plug from the laptop into it and click the laptop. both are emulated chips running real code, and their pins are part of the circuit, so they brown out, short and burn like the rest.

**esp32-c3** runs real micropython. f5 runs the script, save it as `main.py` to start it at power up. upload any file from your pc with the button or by dropping it on the window. the oled is an ssd1306 on real i2c.

**arduino nano** runs sketches. the examples and any `.hex` file work right away. to compile your own you need the arduino ide on your pc, opened once so it downloads its compiler. your installed libraries work too. theres no bootloader, uploads go straight into flash. usb gives it 4.7 V, VIN wants 7 to 12 V, 12 V on the 5V pin kills it.

examples say what to wire where in their first lines.

not emulated on the esp32: wifi, bluetooth, spi, rmt (so no neopixels).

## saves

start takes you to a conveyor of saves, esc goes back. the plus makes a new one, type a name and pick any part as its icon. it saves by itself every second and when you quit.

files are plain json in `%APPDATA%\polymer-fruit\saves`, `~/Library/Application Support/polymer-fruit/saves` or `~/.local/share/polymer-fruit/saves`. set `POLYMER_SAVES` to use another folder. delete a file to delete that save.

## first circuit

red lead in the top + rail, black lead in the top - rail. button across the middle. red wire from + to button leg 1, 220Ω from leg 3 to the led +, black wire from led - to the - rail. play, hold the button.

fuses are one use: fine at their rating, gone in half a second at double, faster past that. right click a blown one and pick a size to replace it. the guard is an overvoltage protector, in, gnd and out: at or above its voltage it cuts the output within microseconds and reconnects a few seconds after the input is fine again. a fuse doesnt care about voltage and a guard doesnt care about shorts, so use both.

displays are common cathode with the usual pinouts. on 2 to 4 digits the segments are shared, so different numbers per digit need fast switching between the digit legs. 1 digit ones sit flush side by side if you want them independent.

point at a part to see which leg is which. legs 1 and 2 are always connected, so are 3 and 4.

## how it works

`crates/sim` is the solver, no graphics in it. it runs on its own thread at 1 MHz realtime. resistors, caps and closed switches get factorised once when something changes, then each step is a few dot products plus a newton solve for the leds. `cargo run --release -p sim --example bench` shows how fast it goes flat out.

leds have real diode curves and die if you average over about 90 mA. the supply is constant voltage until it hits the current limit.

`crates/esp` is the esp32-c3 (rv32imc), `crates/avr` the atmega328p. after changing a sketch in `scripts/arduino` run `cargo test build_examples -- --ignored` to rebuild its `.hex`.

`src/board.rs` is the hole layout, `parts.rs` the components, `wires.rs` the jumper wires and pliers, `bench.rs` the desk, supply, tray and bin, `edit.rs` the mouse, `play.rs` turns the board into a circuit, `c3.rs` and `nano.rs` the power and pins of the boards, `gadgets.rs` the sensor, servo and chips, `laptop.rs` the laptop, `menu.rs` and `saves.rs` the start menu and save files.

`texture.rs` makes every surface (chip tops, brushed metal, foam, fingerprints) from a height map, `title.rs` is the solder pool, `scope.rs` the oscilloscope, `avoid.rs` moves wires over and around parts so they stay visible.

`--fast`, `--medium` and `--high` override the graphics setting for one run. `--script file` plays back fake mouse input, see `tests/goal.txt`.

fonts are Inter and IBM Plex Sans, licences are in `assets/fonts`. the `.hex` files in `scripts/arduino` contain parts of the arduino core (LGPL 2.1, https://github.com/arduino/ArduinoCore-avr), their source is right next to them. micropython is MIT. `assets/donny.png` is the 2023 booking photo released by the fulton county sheriffs office, from [wikipedia](https://en.wikipedia.org/wiki/File:Donald_Trump_mug_shot.jpg), cropped and resized. swap the file for any square png if you want another logo.
