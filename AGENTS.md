# Trash sorter setup

This folder sorts one light piece at a time. A side webcam sees the front of a pile. Gemini labels it trash, recycling, or unknown. The miniArm plays saved joint angles and drops the piece into one of two bowls. Do not change that cycle. Change the serial port, the camera index, and the pose numbers when the hardware disagrees.

Demo pieces are empty and light: an empty bottle, an empty can, cardboard, a wrapper. A full can or a glass jar is too heavy. The arm always grabs the same taught spot. It does not search the pile. One piece sits alone in the camera window, with a gap before the rest of the pile. A person slides the next piece to the front between cycles.

## Software

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and set `GEMINI_API_KEY`. Never commit `.env`.

Check the key without the arm:

```bash
python check_classify.py some_photo.jpg
python sorter.py --dry-run
```

## Flash

Battery switch off. Bluetooth module unplugged. USB cable to the Uno. Upload `arm_serial/arm_serial.ino` to an Arduino Uno. Then turn the battery pack on before any servo moves. USB power alone makes the arm droop and reboot.

The sketch speaks 115200 baud. A line is `claw,wrist,elbow,shoulder,base`. `-1` holds that servo. `B` beeps. The claw horn is mirrored in the sketch. The buzzer is pin 11. The RGB LED is not driven.

## Poses

`poses.json` ships a parked stance, not this table. Run `python sorter.py --teach` with the battery on and save every pose before the first real sort.

Teach keys, with the window focused:

- `1`–`5` select claw, wrist, elbow, shoulder, base
- `,` `.` nudge 1 degree, `-` `=` nudge 5
- `h` home, `v` hover, `p` pickup, `y` carry, `r` drop trash, `e` drop recycling
- `o` save the current claw angle as open, `c` as closed
- `q` quit

Order: home (up, claw open, clear of the pile), hover (above the front piece), pickup (claw on that piece), close on a real object and press `c`, carry (lifted, wrist level), drop over the trash bowl with the wrist tipped, drop over the recycling bowl the same way. Each save writes `poses.json`.

Carry and drop keep the claw at the closed angle. Hover, pickup, and home move it to the open angle.

## Run

```bash
python sorter.py
python sorter.py --camera 1
python sorter.py --port COM4
```

Space sorts once. `t` teaches. `q` quits. `unknown` beeps and stays home. If the pinch slips, teach pickup and claw closed again. If the arm hits a bowl, teach that drop again.
