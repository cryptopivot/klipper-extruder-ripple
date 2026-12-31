# Extruder ripple correction for Klipper

**Takes the "wood grain" out of your walls.** One file, no new parts.

![The same cube, correction off and on](docs/wall.png)

Slanted little dashes on every wall, on a printer where everything else is right? One cause is the extruder motor itself. A stepper motor doesn't turn perfectly evenly. In every 4 full steps it runs a hair ahead and then a hair behind, so a little too much plastic comes out, then a little too little, over and over.

On our Voron 2.4 that hair is about 0.15 degrees. It was enough to see.

This add-on moves the extruder by the exact opposite, tied to the driver's true angle, after pressure advance.

## What it does and doesn't do

| | |
|---|---|
| **Fixes** | The extruder motor's own repeat: short slanted dashes, always the same length |
| **Doesn't fix** | Gear teeth and gears that run out of round, backlash, ringing, wet filament, X/Y motor patterns |

**What we measured.** We printed a blind test cube with the correction on two walls and not on the other two. In photos, the motor's part went down by about 94%. All the unevenness along the lines together, which includes the gears, got 1.8 to 3 times smaller. By eye it's a finer difference than the numbers sound, and it shows most on shiny filament.

That cube (the picture above) had the correction written into its print file. It was the test before the add-on existed. The add-on does the same thing live: on the real printer we measured 13.09% where 13.1% was asked for.

**Tested on two printers, both ours:**

| Printer | Extruder | Driver, current | Our numbers |
|---|---|---|---|
| Voron 2.4 | Clockwork 2, LDO motor | TMC2209, 0.265 A | 13.1% at 143.4, and 7.5% at 290 twice per turn |
| Ender 3 | Clockwork 2, LDO motor | TMC2209, 0.37 A | 15.5% at 135 |

Your motor is not our motor, so find your own numbers. It takes two small prints.

## Is it the motor?

Measure from one dash to the next along the wall. If it's the motor, you get this:

```
repeat in mm = 4 x rotation_distance / gear_ratio / full_steps_per_rotation x 2.405 / (layer height x line width)
```

2.405 is the cross section of 1.75 mm filament. For a Clockwork 2 with a 200 step motor, 0.2 mm layers and 0.45 mm lines, that's about 2.4 mm. If your dashes are much longer or shorter, it's something else and this won't help.

## Install

You need Klipper v0.13.0-196 (August 11, 2025) or newer, a TMC driver on the extruder that Klipper talks to (UART or SPI), and gcc on the Pi. We run it on v0.14.0-20, and on v0.13.0-745 before that. Other versions, and forks like Kalico, are not tested.

```
cd ~
git clone https://github.com/cryptopivot/klipper-extruder-ripple.git
cd klipper-extruder-ripple
./install.sh
```

Add this to `printer.cfg`. With 0 it does nothing yet:

```
[extruder_ripple]
percent: 0
degrees: 0
```

Then `sudo systemctl restart klipper`. Type `EXTRUDER_RIPPLE` in the console. It should say it's on, with nothing set. If something is wrong, it says what.

## Find your numbers

Slice a box, 50 x 50 x 40 mm, in **spiral vase mode**, 0.2 mm layers, one steady wall speed around 50 mm/s. Shiny or metallic filament shows it best.

### Print 1: the degrees

Put these two lines at the very end of your slicer's start code, after the purge line:

```
EXTRUDER_RIPPLE PERCENT=12
TUNING_TOWER COMMAND=EXTRUDER_RIPPLE PARAMETER=DEGREES START=0 STEP_DELTA=30 STEP_HEIGHT=3
```

The degrees now change every 3 mm of height:

| Height (mm) | 0 | 3 | 6 | 9 | 12 | 15 | 18 | 21 | 24 | 27 | 30 | 33 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Degrees | 0 | 30 | 60 | 90 | 120 | 150 | 180 | 210 | 240 | 270 | 300 | 330 |

Hold the box under one lamp and tilt it until the grain jumps out. **Look for the smooth band.** It's narrow and stands out. The rough part is wide and looks much the same all over. If the smooth part sits between two bands, take the number in the middle. If all bands look the same, your grain has another cause.

![Our own box: the smooth band is 15 to 18 mm up, at 150 degrees](docs/finder-box.jpg)

This is our Voron's box. The band at 150 was the smoothest, to the eye and in three photos. Our own number, found earlier with other cubes, is 143.4, so the box lands close enough to start with.

### Print 2: the percent

The same box, with your degrees in the first line:

```
EXTRUDER_RIPPLE DEGREES=140
TUNING_TOWER COMMAND=EXTRUDER_RIPPLE PARAMETER=PERCENT START=0 STEP_DELTA=2 STEP_HEIGHT=3
```

Now every 3 mm adds 2 percent: 0 at the bottom, 12 at 18 mm, 24 at 36 mm. Keep this box under 45 mm tall, because above 30 percent the add-on refuses and the print stops with an error.

This one is harder to see than print 1, because the grain fades out slowly and comes back slowly. Find where the dashes disappear coming from the bottom, then where they come back near the top, and take the middle. A straight-on photo with the lamp from the side helps. A percent or two beside the best is hard to see, so don't chase it.

![Our own second box: least grain at 12 to 14 percent](docs/finder-box-2.jpg)

This is our Voron's second box, printed with the 150 degrees from the first one. By eye we weren't sure. Measured in the photo, 12 and 14 percent had the least grain. Our own number, found earlier with other cubes, is 13.1.

Put your two numbers into `printer.cfg`, take the lines out of your start code, and restart.

> We've printed both boxes ourselves, on the Voron, and they came out close to the numbers from our special cubes. If you print them, tell us how it went.

### Fine tuning

`percent_2` and `degrees_2` correct a second wave, twice per turn. On our Voron it was worth 7.5%, but it's fainter, so do the first wave first. `percent_3` and `percent_4` exist too. All of them together can't go over 30.

## Commands

| Command | What it does |
|---|---|
| `EXTRUDER_RIPPLE` | Shows what is set |
| `EXTRUDER_RIPPLE ENABLE=0` | Off, until the next restart |
| `EXTRUDER_RIPPLE PERCENT=12 DEGREES=140` | Changes it live, softly, also during a print |

More options for the section: `enabled: False`, and `stepper: extruder1` for another extruder (not tested on a real one).

## If something goes wrong

If there's no compiler, or the driver can't be read, the correction stays off and the printer prints on as before. The reason is in `klippy.log` and in the answer to `EXTRUDER_RIPPLE`.

Find your numbers again after a new motor, a new driver or a new current.

To remove it, take the section out of `printer.cfg`, delete the link `~/klipper/klippy/extras/extruder_ripple.py`, and restart Klipper.

This is not part of Klipper and the Klipper team doesn't support it. Take it out before you ask them for help. Use it at your own risk.

## Who did it first

The idea isn't new. We only brought it to Klipper extruders, because we couldn't find one ready to use.

- **Prusa** had an [extruder linearity correction](https://help.prusa3d.com/article/extruder-linearity-correction-calibration_2254) on the MK3, inside the motor driver.
- **[tetsu97/klipper-phase-correction](https://github.com/tetsu97/klipper-phase-correction)** does it in Klipper for the X and Y motors. If your pattern comes from those, look there. We used none of its code.
- **[Klipper](https://github.com/Klipper3d/klipper)** makes all of this possible, `TUNING_TOWER` included.

## License

GPL-3.0, like Klipper.

Built by Field Pivot with help from our AI crew.
