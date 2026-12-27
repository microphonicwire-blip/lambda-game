# foodsafe curium

3d pcb workbench. cut a board, drill it, spray traces, solder parts in, plug in power and see if it works. rust + bevy 0.20, everything on screen and every sound is generated in code. sibling of polymer-fruit.

```
cargo run --release
```

first build takes a while (bevy is big), after that its seconds. on linux you need `libasound2-dev libudev-dev libwayland-dev libxkbcommon-dev pkg-config`.

## first board

a button, an led, and 5 V.

1. drag the blank pcb from the tray onto the saw. type `40x30`, enter.
2. grab the power terminal, press r until the openings face left, hold it at the left edge of the board. press d, it drills the holes for you. click to drop it in.
3. same for the button, a 220Ω resistor (enter closes the value panel) and the red led. d drills, click places.
4. press 3 and spray: terminal left to button leg 1, button leg 3 to one side of the resistor, other side to led +, led - to terminal right. point at a leg to see its name.
5. press 4, the board flips. hold the mouse on every leg until it dings.
6. press 1, then f to flip it back. red lead in the left side of the terminal, black in the right.
7. tab, hold the button.

should be about 14 mA. if its dark, point at the copper in play mode and see where the 5 V stops.

## esp32

its the bare chip, an emulated esp32-c3 that boots the real rom and micropython. nothing is done for you, so it needs what a real one needs:

- 3.3 V on 3V3 and ground on GND. usb is 5 V and kills it, so put the 3.3V regulator in between, with a 10uF on its output
- 10k from EN up to 3V3, or it never starts
- D+ and D- to the same pins on the usb-c port, for code. without them it still runs from any 3.3 V

the usb-c port goes at the edge of the board, opening out (away from you, r rotates it). VBUS is the 5 V. two cables hang off the laptop. the black a to c one always gives power. the white c to c one only turns on when CC1 or CC2 has 5.1k to ground, same as real life. usb-c works for boards without a chip too.

tab turns it on, then click the laptop. examples are in there, f5 runs.

a real c3 is a 5x5 mm thing with pads underneath. this one has legs so you can drill for it, the pins are the same signals.

## controls

| | |
|---|---|
| 1 | hand |
| 2 | drill, click to drill, right click fills it back in |
| 3 | traces, click a start and an end, shift + wheel for thickness, right click scrapes one off |
| 4 | solder, hold on a leg from the back, right click sucks it off |
| 5 | snip the long legs |
| 6 | multimeter, works with the power on or off |
| 7 | copper fill, click a leg (usually ground) and it fills the side around everything else. click more legs to join them |
| 8 | text on the board. shift + wheel for size, arrows turn it |
| x | see the copper on the other side, in blue. always on while you make traces |
| v | with the power on, dots show where the current goes |
| f | flip the board. while drilling, look up a part and get blue circles where its pins go |
| d | drill whats missing for the part in your hand |
| r | rotate |
| shift click | place it and grab another |
| type a number | value of a resistor, cap or display, like `4.7k`, `22p`, `100u` |
| right click a resistor, cap, pot, fuse or guard | slider and text box for its value |
| / | search the tray |
| wheel over the tray, or drag the belt | move the conveyor |
| ctrl z / ctrl y | undo, redo |
| wheel, middle drag, h | zoom, pan, reset the view |
| drag or scroll a supply knob | volts and amps, shift for fine |
| tab | edit and play |
| drag the board to the bin | start over |
| f1 | all of this, in the game |


## oscilloscope

it sits on the power supply. drag its probes (yellow and blue) onto a leg, a hole or a trace, any time. click its screen for a big one. scroll on that changes the time, shift and scroll the volts. the white button picks settings that fit the signal. ground is the black lead, or the usb port.

## layers

copper on the side youre looking at is copper coloured, the other side is blue. when a trace has to dive under something the preview shows the part on the other side as blue dashes, with a ring at every via.

in play mode dots run along the copper the way the current goes. faster is more current, blue is ground and red is the highest voltage on the board.

## making it for real

the board button at the top has colours, the printed outlines, and export gerbers. that writes a zip with copper, mask, print, outline and drill files into a `gerbers` folder next to the saves, which is what board houses want. check it in a gerber viewer before you pay for one, and mind that the esp32 footprint here isnt the one of a real chip.

## finding pins

with the drill out, press f and type a part: `led`, `resistor`, `esp`. click to put the layout down, r rotates, q and e make resistors longer. every pin gets a blue circle with its name, drill inside of them or press d for all. circles go away as the holes get drilled, right click removes a layout, and so does putting the drill down.

## measuring

left click puts the red tip down, right click the black one. with the power on you get volts (black is on ground if you dont place it), and for things that move also the range, frequency, duty and a little scope picture. with it off you get ohms, a beep if two spots are connected, and the forward voltage of a diode. from the front you touch the leg, from the back the copper around it, so a bad joint shows up as a difference.

## fuse and guard

the fuse blows above its amps, faster the further you go. the guard cuts the power above its volts and tries again after a while. amps, volts and seconds are all settings. a blown fuse has to come out: desolder it, right click it, enter.

## how real is it

holes sit on a 0.635 mm grid, a quarter of the usual 2.54 mm pitch. traces run at 45 degrees and keep 0.2 mm apart. if going around is too far, the router dives to the other layer through vias.

the circuit is solved every microsecond. every trace has the resistance of 35 um copper at its real length and width, and heats up with current. too much and it burns through. a joint you left too early is cold and barely conducts, too much solder runs into the hole next to it.

not in there: capacitance and inductance of traces, heat from soldering killing parts. a copper fill counts as perfect, it has no resistance.

## saves

the game opens on a conveyor of saves. the plus makes a new one. it saves by itself every second and when you quit. plain json in `%APPDATA%\foodsafe-curium\saves`, `~/Library/Application Support/foodsafe-curium/saves` or `~/.local/share/foodsafe-curium/saves`. set `CURIUM_SAVES` to use another folder.

## tests

```
cargo test --workspace
cargo run -- --script tests/goal.txt --blind
```

the second one builds the first board with a fake mouse and prints what the circuit does. `OUT` in the script is where screenshots go. leave `--blind` off to watch it.
