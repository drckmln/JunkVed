# JunkVend prototype bring-up

## Proposal decisions

The written proposal (pp. 1–2) takes precedence where its diagrams differ:
QCitizen **QR**, fixed **pesos per accepted bottle**, and redemption with an
authorized attendant. The Pi owns the price table (`rpi/config.py`); the ESP32
handles sensor and actuator commands. Weight is recorded and validated, never
multiplied by a rate. The current prototype values are ₱0.50 small, ₱1.00 medium,
and ₱1.50 large. Bring one test bottle per scan; the optional singulator is
bounded by cradle presence, its pulse limit, and one credited bottle per scan.

## 1. Prepare the ESP32 on the bench

1. In Arduino IDE, open `esp32/firmware/junk_vend_esp32.ino` using a sketch
   directory named `junk_vend_esp32` if the IDE asks. Select the matching ESP32
   board and install **ArduinoJson 7**, **HX711 (Bogdan Necula)** and
   **ESP32Servo**. Disconnect actuator power for the initial sensor tests.
2. Match the GPIOs in the sketch to the wiring. Level-shift any 5 V signals
   reaching an ESP32 input, including the ultrasonic echo. Use the actuator
   power supply, common ground, and the team's motor-driver wiring; power the
   motor through the driver, not an ESP32 GPIO.
3. Flash the sketch and close Arduino Serial Monitor. On the Pi, run the probe
   twice: first with the cradle empty and then with a known test mass. Subtract
   the **empty** `counts` from the **loaded** `counts` and divide by the known
   grams. Set the signed result as `COUNTS_PER_GRAM` and flash again. Deposit
   mode deliberately refuses to run with the initial `0.0` value. Check the IR
   reading with and without a bottle and measure both bin distance endpoints
   with the sensor mounted, keeping the full mark outside its blind zone.

   ```bash
   python rpi/kiosk_operator.py probe --port /dev/ttyUSB0
   ```

4. Add actuator power after checking direction and travel. Leave the feeder
   disabled for manual one-at-a-time bench tests. To use the optional L298N
   feeder, verify `FEED_ENABLE`, `FEED_IN1` and `FEED_IN2` in the sketch, remove
   the EN jumper if using an external enable signal, set `FEEDER_ENABLED = true`,
   and set `JUNKVEND_FEEDER=1` on the Pi. Verify that one bounded pulse moves
   at most one bottle to the cradle and stops when IR detects it.

## 2. Run the Raspberry Pi controller

Install `rpi/requirements.txt` in the Pi's Python environment. For a CSI Pi Camera
Module, install `python3-picamera2` through Raspberry Pi OS and use a virtual
environment with `--system-site-packages`. Test the camera with `rpicam-hello`.
For a USB camera, use the default OpenCV device or set
`JUNKVEND_CAMERA_SOURCE` to its stable V4L2 device path. Set the Pi clock/timezone
before recording deposits (`Asia/Manila`).

1. Prepare the detector weights before going offline. Run the webcam test
   once to download `yolov8n.pt`, then copy it into `rpi/ai/models/` on the Pi
   beside the tracked `best.onnx`. Alternatively set `JUNKVEND_BOTTLE_DETECTOR`
   to the local detector file. Train and copy `pet_acceptance.onnx` to the Pi
   following [PET_MODEL.md](PET_MODEL.md), or set `JUNKVEND_PET_MODEL` to the
   trained model’s path. Real deposits require that model. Test the presentation
   bottles in the actual chamber lighting; visual profiles and weight limits
   do not prove PET material.
2. Use the same terminal environment for operator commands and the controller.
   Replace these example device paths and distances with your measured values.

   ```bash
   export JUNKVEND_MOCK=0
   export JUNKVEND_ESP32_PORT=/dev/serial/by-id/usb-your-esp32
   export JUNKVEND_QR_DEVICE=/dev/input/by-id/usb-your-scanner-event-kbd
   export JUNKVEND_PRINTER_DEVICE=/dev/usb/lp0
   export JUNKVEND_BIN_EMPTY_CM=60 JUNKVEND_BIN_FULL_CM=25
   # For CSI only: export JUNKVEND_CAMERA_SOURCE=picamera2
   ```

   The GM65 HID scanner must be in US-keyboard mode with Enter as suffix. Use
   the dedicated scanner event device, not the system keyboard. A serial
   scanner can instead use `JUNKVEND_QR_SERIAL_PORT` and `JUNKVEND_QR_BAUD`;
   configure a newline suffix. For an ESC/POS serial printer use
   `JUNKVEND_PRINTER_SERIAL_PORT` and `JUNKVEND_PRINTER_BAUD` instead of the
   raw USB printer device. Give the kiosk Linux account access to its device
   nodes; do not let another app hold the same port.
3. Use a controlled demo account. Real mode uses `rpi/junkvend_hardware.db`
   separately from the seeded laptop database. Enter the exact decoded ID of
   a test card, or pre-enroll verified residents in a staffed setup:

   ```bash
   python rpi/kiosk_operator.py enroll DEMO-QC-01 'Demo Resident'
   python rpi/main.py
   ```

   Open `http://127.0.0.1:8000/kiosk` full screen on the Pi's HDMI display,
   `/admin` for Barangay monitoring, and `/citizen` to view balance and history.
   The screen displays the category, weight, fixed value, earned amount, balance,
   reference, and storage fill. If your display is an I²C character LCD rather
   than an HDMI display, its driver and pinout still need to be integrated.
   Use synthetic data for any LAN presentation. The current web views are
   local prototype interfaces; real resident access over a shared network
   still needs account authentication and per-user authorization.

## 3. Rehearse the presentation

| Check | Expected result |
| --- | --- |
| Scan unknown QR, then registered test QR | Unknown ID cannot start a deposit; registered ID can. |
| Test one known empty PET bottle | Cradle detects it, screen shows size and weight, gate routes it to storage, receipt prints, and both dashboards show the same reference and balance. |
| Try a can, an uncertain object, and a PET bottle with a measured excessive weight | Reject gate operates once, and none of the attempts credits the account. Verify visually; low-confidence and wrong material must be tested in the real chamber. |
| Simulate a jam on a guarded bench, or use the software test | If sorting is uncertain, no credit is applied and intake stops. Inspect the physical destination before reconciling. |
| Raise the measured bin level | Collection alert at 85%; intake pauses at 95%. After emptying it, verify the measured level before logging collection. |
| Disconnect the internet with a locally enrolled account | Deposits and the local dashboards still work; cloud writes retry after connectivity returns. Disconnecting the printer must not credit twice. |
| Rehearse redemption | Staff verify ID and handle redemption at the counter; the kiosk does not hand out cash. |

The operator can log a sensor-confirmed empty bin from the admin dashboard if
`JUNKVEND_ADMIN_TOKEN` is set. The token and operator's name are required in
hardware mode. Set `JUNKVEND_REDEEM_MIN_PHP` to the team's **approved** minimum
balance before authorized staff record a redemption locally, for example
`python rpi/kiosk_operator.py redeem DEMO-QC-01 1.00 --operator 'Demo Clerk'`.

If the kiosk stops after an uncertain route, stop the controller, inspect the
chute, and run `python rpi/kiosk_operator.py pending`. Use
`python rpi/kiosk_operator.py resolve <reference> accepted --operator 'Demo Clerk'`
only if the bottle is confirmed in accepted storage; otherwise select
`rejected` after confirming it was returned. Restart with the cradle empty.

For live cloud sync, apply `rpi/cloud/supabase_schema.sql` in a **fresh**
Supabase project, then set `SUPABASE_URL` and `SUPABASE_SERVER_KEY` on the Pi.
The prototype mirrors accepted deposits, current balances, machine status, and
queued collection, alert, and redemption audit events. If using an existing
Supabase schema, check column names, constraints and permissions first. Set
`SEMAPHORE_API_KEY` and `BARANGAY_CONTACT_NUMBER` for SMS; verify one actual
message on the recipient's phone during rehearsal. The dashboard distinguishes
an active collection alert from a submission accepted by the SMS gateway.

Laptop fallback (no prototype required):

```powershell
python -X utf8 -m unittest discover -s rpi/tests -v
python rpi/test_mock.py
python rpi/main.py
```

Show `/kiosk`, `/admin`, and `/citizen` during the simulated cycles. This
exercises the workflow, not physical wiring, scale calibration, or SMS receipt.
